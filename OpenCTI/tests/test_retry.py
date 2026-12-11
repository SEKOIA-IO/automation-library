"""Retry policy against a real local HTTP server (requests_mock bypasses the transport adapter)."""

import json
import socket
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

import pytest

from opencti_modules.action_list_marking_definitions import ListMarkingDefinitions
from opencti_modules.client import RETRY_AFTER_MAX, RETRY_TOTAL

MARKINGS = {
    "data": {
        "markingDefinitions": {
            "edges": [{"node": {"id": "m1", "definition": "TLP:CLEAR"}}],
            "pageInfo": {"hasNextPage": False, "endCursor": "c", "globalCount": 1},
        }
    }
}


@pytest.fixture(autouse=True)
def sleeps() -> Iterator[list[float]]:
    """Records the waits of urllib3 (backoff and Retry-After) instead of sleeping."""
    recorded: list[float] = []
    with patch("urllib3.util.retry.time.sleep", recorded.append):
        yield recorded


@pytest.fixture(autouse=True)
def allow_plain_http():
    """The local test servers speak plain HTTP, refused by the module outside the tests."""
    with patch("opencti_modules.client.ALLOWED_SCHEMES", frozenset({"https", "http"})):
        yield


Response = tuple[int, dict[str, str], dict | None]


def serve(responses: Callable[[int], Response]) -> Iterator[tuple[str, list[int]]]:
    """Local GraphQL server answering responses(hit number) to each POST; yields (url, hits)."""
    hits: list[int] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            hits.append(1)
            status, headers, payload = responses(len(hits))
            body = json.dumps(payload).encode() if payload is not None else b""
            self.send_response(status)
            for name, value in {"Content-Type": "application/json", **headers}.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", hits
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def flaky_server() -> Iterator[tuple[str, list[int]]]:
    """Answers 503 twice, then the markings."""
    yield from serve(lambda hit: (503, {}, None) if hit < 3 else (200, {}, MARKINGS))


@pytest.fixture
def unavailable_server() -> Iterator[tuple[str, list[int]]]:
    """Always answers 503."""
    yield from serve(lambda hit: (503, {}, None))


@pytest.fixture
def throttling_server() -> Iterator[tuple[str, list[int]]]:
    """Answers 429 with a one-hour Retry-After, then the markings."""
    yield from serve(lambda hit: (429, {"Retry-After": "3600"}, None) if hit == 1 else (200, {}, MARKINGS))


@pytest.fixture
def silent_server() -> Iterator[tuple[str, list[int]]]:
    """Accepts connections and never answers."""
    hits: list[int] = []
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(10)
    connections = []

    def accept():
        while True:
            try:
                connection, _ = listener.accept()
            except OSError:
                return
            connections.append(connection)
            hits.append(1)

    threading.Thread(target=accept, daemon=True).start()
    yield f"http://127.0.0.1:{listener.getsockname()[1]}", hits
    listener.close()
    for connection in connections:
        connection.close()


def test_503_is_retried(make_action, flaky_server, sleeps):
    url, hits = flaky_server
    action = make_action(ListMarkingDefinitions, base_url=url)
    result = action.run({})

    action.error.assert_not_called()
    assert [m["definition"] for m in result["items"]] == ["TLP:CLEAR"]
    assert len(hits) == 3
    assert sleeps == [2]  # exponential backoff, factor 1: 0 s (no wait) then 2 s


def test_retries_are_exhausted(make_action, unavailable_server):
    url, hits = unavailable_server
    action = make_action(ListMarkingDefinitions, base_url=url)
    assert action.run({}) is None

    assert len(hits) == 1 + RETRY_TOTAL
    action.error.assert_called_once()
    assert action.error.call_args.args[0] == "OpenCTI returned an HTTP error (status 503): "


def test_retry_after_is_capped(make_action, throttling_server, sleeps):
    url, hits = throttling_server
    action = make_action(ListMarkingDefinitions, base_url=url)
    result = action.run({})

    action.error.assert_not_called()
    assert result["items"]
    assert len(hits) == 2
    assert sleeps == [RETRY_AFTER_MAX]  # not 3600


def test_read_timeout_is_not_retried(make_action, silent_server):
    url, hits = silent_server
    with patch("opencti_modules.client.REQUESTS_TIMEOUT", (2, 0.5)):
        action = make_action(ListMarkingDefinitions, base_url=url)
        assert action.run({}) is None

    assert action.error.call_args.args[0].startswith(f"Unable to reach OpenCTI at {url}")
    assert len(hits) == 1


def test_refused_connection_is_retried(make_action, sleeps):
    """other=0 stops TLS retries only: a refused connection still uses the connect budget."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    url = f"http://127.0.0.1:{listener.getsockname()[1]}"
    listener.close()  # nothing listens any more: connection refused

    action = make_action(ListMarkingDefinitions, base_url=url)
    assert action.run({}) is None

    assert sleeps == [2, 4]  # 3 retries: 0 s (no wait), 2 s, 4 s
    assert action.error.call_args.args[0].startswith(f"Unable to reach OpenCTI at {url}")
