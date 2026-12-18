"""Regression test: the intake session must survive the event loop restarts done by `run()`."""

import asyncio
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from connectors import AbstractAwsConnector, AbstractAwsConnectorConfiguration, AwsModule


class _IntakeHandler(BaseHTTPRequestHandler):
    """Minimal intake accepting batches of events."""

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.received.extend(body["jsons"])  # type: ignore[attr-defined]
        payload = json.dumps({"event_ids": [f"id-{i}" for i in range(len(body["jsons"]))]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def intake_server() -> Iterator[HTTPServer]:
    server = HTTPServer(("127.0.0.1", 0), _IntakeHandler)
    server.received = []  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


class _PushingConnector(AbstractAwsConnector):
    """Connector pushing the given events, then optionally failing."""

    async def next_batch(self) -> tuple[int, list[int]]:
        return 0, []


def test_push_after_event_loop_restart(
    aws_module: AwsModule, symphony_storage: Path, intake_key: str, intake_server: HTTPServer
) -> None:
    """Push on a new event loop after an error escaped from the previous one (see `run()`)."""
    connector = _PushingConnector(module=aws_module, data_path=symphony_storage)
    connector.configuration = AbstractAwsConnectorConfiguration(
        intake_key=intake_key,
        intake_server=f"http://127.0.0.1:{intake_server.server_port}/",
    )
    connector._running = True  # type: ignore[attr-defined]

    async def push_then_fail() -> None:
        assert len(await connector.push_data_to_intakes(events=["first"])) == 1
        raise RuntimeError("boom")

    # same pattern as AbstractAwsConnector.run(): one new loop per outer iteration, closed after an error
    loop = asyncio.new_event_loop()
    try:
        with pytest.raises(RuntimeError, match="boom"):
            loop.run_until_complete(push_then_fail())
    finally:
        loop.run_until_complete(loop.shutdown_asyncgens())
        loop.close()

    loop = asyncio.new_event_loop()
    try:
        result = loop.run_until_complete(connector.push_data_to_intakes(events=["second"]))
    finally:
        loop.run_until_complete(connector.close_session())
        loop.run_until_complete(loop.shutdown_asyncgens())
        loop.close()

    assert len(result) == 1
    assert intake_server.received == ["first", "second"]  # type: ignore[attr-defined]
