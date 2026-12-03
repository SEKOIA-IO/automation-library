"""Retry policy against a real local HTTP server (requests_mock bypasses the transport adapter)."""

import json
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

import pytest

from opencti_modules.action_list_marking_definitions import ListMarkingDefinitions

MARKINGS = {
    "data": {
        "markingDefinitions": {
            "edges": [{"node": {"id": "m1", "definition": "TLP:CLEAR"}}],
            "pageInfo": {"hasNextPage": False, "endCursor": "c", "globalCount": 1},
        }
    }
}
ALLOWED = {"data": {"me": {"allowed_marking": [{"id": "m1"}]}}}


@pytest.fixture(autouse=True)
def fast_backoff():
    with patch("urllib3.util.retry.Retry.sleep", lambda *args, **kwargs: None):
        yield


@pytest.fixture(autouse=True)
def allow_plain_http():
    """The local test servers speak plain HTTP, refused by the module outside the tests."""
    with patch("opencti_modules.client.ALLOWED_SCHEMES", frozenset({"https", "http"})):
        yield


@pytest.fixture
def flaky_server() -> Iterator[tuple[str, list[int]]]:
    """Answers 503 twice, then the allowed markings and the markings."""
    hits: list[int] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            query = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["query"]
            hits.append(1)
            if len(hits) < 3:
                self.send_response(503)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = json.dumps(ALLOWED if "allowed_marking" in query else MARKINGS).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", hits
    server.shutdown()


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


def test_503_is_retried(make_action, flaky_server):
    url, hits = flaky_server
    action = make_action(ListMarkingDefinitions, base_url=url)
    result = action.run({})

    action.error.assert_not_called()
    assert [m["definition"] for m in result["items"]] == ["TLP:CLEAR"]
    assert len(hits) == 4  # allowed markings query: 2 x 503 then 200, then the listing


def test_read_timeout_is_not_retried(make_action, silent_server):
    url, hits = silent_server
    with patch("opencti_modules.client.REQUESTS_TIMEOUT", (2, 0.5)):
        action = make_action(ListMarkingDefinitions, base_url=url)
        assert action.run({}) is None

    assert action.error.call_args.args[0].startswith(f"Unable to reach OpenCTI at {url}")
    assert len(hits) == 1
