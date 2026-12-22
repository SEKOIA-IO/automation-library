"""Tests related to the Azure Key Vault connector."""

import gzip
from codecs import BOM_UTF8
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import meteorjson
import pytest
from azure.storage.blob import BlobProperties
from sekoia_automation.module import Module

from connectors.blob import AzureBlobConnectorConfig, azure_blob
from connectors.blob.azure_key_vault import AzureKeyVaultConnector
from tests.connector.blob import collect
from tests.connector.blob.test_azure_blob import FakeBlobStorage


def audit_event(index: int) -> dict[str, Any]:
    return {
        "time": "2026-12-04T10:00:00.0000000Z",
        "category": "AuditEvent",
        "operationName": "SecretGet",
        "correlationId": f"correlation-{index}",
    }


def audit_events(count: int, start: int = 0) -> list[dict[str, Any]]:
    return [audit_event(index) for index in range(start, start + count)]


def json_lines(*documents: Any, newline: bytes = b"\n") -> bytes:
    return b"".join(meteorjson.dumps(document) + newline for document in documents)


def serialized(*events: Any) -> list[str]:
    return [meteorjson.dumps(event).decode("utf-8") for event in events]


def pushed_events(connector: AzureKeyVaultConnector) -> list[str]:
    return [event for call in connector.push_data_to_intakes.call_args_list for event in call.kwargs["events"]]


def warnings(connector: AzureKeyVaultConnector) -> list[str]:
    return [call.kwargs["message"] for call in connector.log.call_args_list if call.kwargs["level"] == "warning"]


@pytest.fixture
def configuration(session_faker, container_name, account_name, account_key) -> AzureBlobConnectorConfig:
    return AzureBlobConnectorConfig(
        intake_key=session_faker.word(),
        container_name=container_name,
        account_name=account_name,
        account_key=account_key,
    )


def make_connector(data_path: Any, configuration: AzureBlobConnectorConfig, push: Any) -> AzureKeyVaultConnector:
    connector = AzureKeyVaultConnector(module=Module(), data_path=data_path)

    # Mock the log function of the connector that requires network access to the api for reporting
    connector.log = MagicMock()
    connector.log_exception = MagicMock()

    connector.push_data_to_intakes = push
    connector.configuration = configuration

    return connector


@pytest.fixture
def connector(symphony_storage, configuration, mock_push_data_to_intakes) -> AzureKeyVaultConnector:
    return make_connector(symphony_storage, configuration, mock_push_data_to_intakes)


@pytest.fixture
def storage(connector) -> FakeBlobStorage:
    fake_storage = FakeBlobStorage()
    connector._azure_blob_storage_wrapper = fake_storage

    with connector.context as cache:
        cache["last_event_date"] = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()

    return fake_storage


@pytest.mark.asyncio
async def test_azure_key_vault_connector_last_event_date(connector):
    """
    Test `last_event_date`.

    Args:
        connector: AzureKeyVaultConnector
    """
    with connector.context as cache:
        cache["last_event_date"] = None

    current_date = datetime.now(timezone.utc).replace(microsecond=0)
    one_hour_ago = current_date - timedelta(hours=1)

    assert connector.last_event_date == one_hour_ago

    with connector.context as cache:
        cache["last_event_date"] = current_date.isoformat()

    assert connector.last_event_date == current_date

    with connector.context as cache:
        cache["last_event_date"] = (one_hour_ago - timedelta(minutes=20)).isoformat()

    assert connector.last_event_date == one_hour_ago


@pytest.mark.parametrize(
    "line,expected",
    [
        (b'{"records": [{"id": 1}, {"id": 2}]}', ['{"id":1}', '{"id":2}']),
        (b'{"records": []}', []),
        (b'{"id": 1, "records": "not a list"}', ['{"id":1,"records":"not a list"}']),
        (b'{"id": 1}', ['{"id":1}']),
        (b'[{"id": 1}, {"id": 2}]', ['{"id":1}', '{"id":2}']),
        (b'"not an object"', ['"not an object"']),
        (b'{"id": 1}\r', ['{"id":1}']),
        (BOM_UTF8 + b'{"id": 1}', ['{"id":1}']),
        (b"", []),
        (b" \t\r", []),
    ],
    ids=[
        "records",
        "no record",
        "records not a list",
        "event",
        "list",
        "scalar",
        "CRLF",
        "BOM",
        "empty",
        "blank",
    ],
)
def test_azure_key_vault_decode_line(connector: AzureKeyVaultConnector, line: bytes, expected: list[str]):
    """Each line gives its events: the records of a document, the items of a list, or the line itself."""
    blob = BlobProperties()
    blob.name = "PT1H.json"

    assert connector._decode(line, len(line), blob) == expected
    connector.log.assert_not_called()


@pytest.mark.asyncio
async def test_azure_key_vault_bom_event_without_newline_is_forwarded_at_once(
    connector: AzureKeyVaultConnector, storage: FakeBlobStorage
):
    """A blob being written holding a single BOM-prefixed event without trailing newline is forwarded at once."""
    (event,) = audit_events(1)
    storage.write("PT1H.json", BOM_UTF8 + meteorjson.dumps(event), modified_at=datetime.now(timezone.utc))

    assert await collect(connector) == serialized(event)


@pytest.mark.asyncio
@pytest.mark.parametrize("encode", [lambda content: content, gzip.compress], ids=["plain", "gzip"])
async def test_azure_key_vault_blob_with_a_records_document(
    connector: AzureKeyVaultConnector, storage: FakeBlobStorage, blob_content: bytes, encode
):
    """A blob holding a single `{"records": [...]}` document (old format) gives one event per record."""
    storage.write("PT1H.json", encode(blob_content))

    assert await collect(connector) == serialized(*meteorjson.loads(blob_content)["records"])
    assert await collect(connector) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("encode", [lambda content: content, gzip.compress], ids=["plain", "gzip"])
async def test_azure_key_vault_json_lines_blob(
    connector: AzureKeyVaultConnector, storage: FakeBlobStorage, blob_content_simple_format: bytes, encode
):
    """A blob in JSON lines gives one event per line."""
    storage.write("PT1H.json", encode(blob_content_simple_format))

    assert await collect(connector) == serialized(*map(meteorjson.loads, blob_content_simple_format.split(b"\n")))


@pytest.mark.asyncio
async def test_azure_key_vault_records_lines(connector: AzureKeyVaultConnector, storage: FakeBlobStorage):
    """A `{"records": [a, b]}` line gives 2 events, among the events of the other lines."""
    a, b, c = audit_events(3)
    storage.write("PT1H.json", json_lines({"records": [a, b]}, c))

    assert await collect(connector) == serialized(a, b, c)


@pytest.mark.asyncio
@pytest.mark.parametrize("newline", [b"\n", b"\r\n"], ids=["LF", "CRLF"])
async def test_azure_key_vault_growing_blob_is_forwarded_once(
    connector: AzureKeyVaultConnector, storage: FakeBlobStorage, newline: bytes
):
    """
    Azure appends events to PT1H.json during the hour: each event is forwarded once over the cycles,
    and only the appended bytes are downloaded (issue: the whole blob was forwarded on every update).
    """
    events = audit_events(7)
    first_content = json_lines(*events[:2], newline=newline)
    storage.write("PT1H.json", first_content)
    assert await collect(connector) == serialized(*events[:2])

    storage.downloads.clear()
    storage.append("PT1H.json", json_lines(*events[2:5], newline=newline))
    assert await collect(connector) == serialized(*events[2:5])
    assert [offset for _, offset, _ in storage.downloads] == [len(first_content) - azure_blob.FINGERPRINT_SIZE]

    # A last event without newline is complete: forwarded at once, and not again once the newline is appended
    storage.append("PT1H.json", meteorjson.dumps(events[5]))
    assert await collect(connector) == serialized(events[5])

    storage.append("PT1H.json", newline + json_lines(events[6], newline=newline))
    assert await collect(connector) == serialized(events[6])

    # Nothing new: nothing downloaded, nothing forwarded
    storage.downloads.clear()
    assert await collect(connector) == []
    assert storage.downloads == []

    assert pushed_events(connector) == serialized(*events)
    connector.log.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("newline", [b"", b"\n"], ids=["without newline", "with newline"])
async def test_azure_key_vault_single_line_blob(
    connector: AzureKeyVaultConnector, storage: FakeBlobStorage, newline: bytes
):
    """A blob holding a single event is forwarded (issue: it was ignored)."""
    event = audit_event(1)
    storage.write("PT1H.json", meteorjson.dumps(event) + newline)

    assert await collect(connector) == serialized(event)
    assert await collect(connector) == []


@pytest.mark.asyncio
async def test_azure_key_vault_invalid_lines_are_skipped(connector: AzureKeyVaultConnector, storage: FakeBlobStorage):
    """Invalid lines (JSON or UTF-8) are skipped with a warning: the other lines and blobs are forwarded."""
    a, b, c = audit_events(3)
    storage.write("0-invalid.json", json_lines(a) + b'{"id":\n' + b'{"user": "caf\xe9"}\n' + json_lines(b))
    storage.write("1-other.json", json_lines(c))

    assert await collect(connector) == serialized(a, b, c)

    assert len(warnings(connector)) == 2
    assert all("0-invalid.json" in message for message in warnings(connector))

    # Not read again
    assert await collect(connector) == []


@pytest.mark.asyncio
async def test_azure_key_vault_truncated_last_line(connector: AzureKeyVaultConnector, storage: FakeBlobStorage):
    """
    A last line being written is forwarded once complete. A last line never completed is skipped with a warning
    once the blob is no longer modified, and the blob is not read again (issue: a truncated blob failed every cycle).
    """
    now = datetime.now(timezone.utc)
    a, b = audit_events(2)
    storage.write("PT1H.json", json_lines(a) + meteorjson.dumps(b)[:20], modified_at=now)
    assert await collect(connector) == serialized(a)

    storage.append("PT1H.json", meteorjson.dumps(b)[20:] + b'\n{"id":', modified_at=now)
    assert await collect(connector) == serialized(b)
    connector.log.assert_not_called()

    # Not modified since: the last line is never completed
    storage.blobs["PT1H.json"].last_modified = now - timedelta(minutes=10)
    with connector.context as cache:
        cache["last_event_date"] = now.isoformat()

    assert await collect(connector) == []
    assert len(warnings(connector)) == 1

    storage.downloads.clear()
    assert await collect(connector) == []
    assert storage.downloads == []


@pytest.mark.asyncio
async def test_azure_key_vault_too_long_line_is_skipped(
    connector: AzureKeyVaultConnector, storage: FakeBlobStorage, monkeypatch
):
    """A line longer than MAX_LINE_SIZE is skipped with a warning, as by the Azure Blob Storage connector."""
    monkeypatch.setattr(azure_blob, "MAX_LINE_SIZE", 100)
    storage.write("PT1H.json", json_lines({"id": 1}, {"records": audit_events(5)}, {"id": 2}))

    assert await collect(connector) == ['{"id":1}', '{"id":2}']
    assert len(warnings(connector)) == 1
    assert "too long" in warnings(connector)[0]


@pytest.mark.asyncio
async def test_azure_key_vault_pretty_printed_document_does_not_block(
    connector: AzureKeyVaultConnector, storage: FakeBlobStorage
):
    """
    A pretty-printed document is read line by line: its lines are skipped with warnings (not supported),
    without blocking the other blobs.
    """
    a, b, c = audit_events(3)
    storage.write("0-pretty.json", meteorjson.dumps({"records": [a, b]}, option=meteorjson.OPT_INDENT_2) + b"\n")
    storage.write("1-other.json", json_lines(c))

    assert await collect(connector) == serialized(c)
    assert warnings(connector)
    assert all("0-pretty.json" in message for message in warnings(connector))


@pytest.mark.asyncio
@pytest.mark.parametrize("records_per_line", [0, 4], ids=["events", "records"])
async def test_azure_key_vault_restart_after_push_failure_without_duplicates(
    connector: AzureKeyVaultConnector, storage: FakeBlobStorage, symphony_storage, configuration, records_per_line
):
    """
    When the push fails in the middle of a blob, the restarted connector resumes after the last forwarded batch:
    no event is forwarded twice or lost (the records of a line are never split between two batches).
    """
    connector.limit_of_events_to_push = 10
    events = audit_events(28)
    lines = (
        [{"records": events[index : index + records_per_line]} for index in range(0, len(events), records_per_line)]
        if records_per_line
        else events
    )
    storage.write("PT1H.json", json_lines(*lines))

    def push_then_fail(events: list[str]) -> list[str]:
        if connector.push_data_to_intakes.await_count > 1:
            raise ConnectionError("intake unavailable")
        return events

    connector.push_data_to_intakes = AsyncMock(side_effect=push_then_fail)
    with pytest.raises(ConnectionError):
        await collect(connector)
    first_batch = connector.push_data_to_intakes.call_args_list[0].kwargs["events"]
    assert len(first_batch) == (12 if records_per_line else 10)

    # The connector restarts
    restarted = make_connector(symphony_storage, configuration, AsyncMock(side_effect=lambda events: events))
    restarted._azure_blob_storage_wrapper = storage

    assert first_batch + await collect(restarted) == serialized(*events)
    assert await collect(restarted) == []


@pytest.mark.asyncio
async def test_azure_key_vault_overwritten_blob_is_read_again(
    connector: AzureKeyVaultConnector, storage: FakeBlobStorage
):
    """A blob overwritten with another content is read again from its start."""
    a, b, c, d, e = audit_events(5)
    storage.write("PT1H.json", json_lines(a, b))
    assert await collect(connector) == serialized(a, b)

    storage.write("PT1H.json", json_lines(c, d, e))
    assert await collect(connector) == serialized(c, d, e)
    assert await collect(connector) == []


@pytest.mark.asyncio
async def test_azure_key_vault_context_without_blob_states(
    connector: AzureKeyVaultConnector, storage: FakeBlobStorage
):
    """
    A context saved by version 2.9.x has no reading state of the blobs: the blobs modified since the checkpoint
    are read from their start (as before, so they are forwarded one last time), then read incrementally.
    """
    now = datetime.now(timezone.utc).replace(microsecond=0)
    with connector.context as cache:
        cache.clear()
        cache["last_event_date"] = (now - timedelta(minutes=10)).isoformat()

    old, a, b, c = audit_events(4)
    storage.write("h=09/PT1H.json", json_lines(old), modified_at=now - timedelta(minutes=20))
    storage.write("h=10/PT1H.json", json_lines(a, b), modified_at=now - timedelta(minutes=5))

    assert await collect(connector) == serialized(a, b)
    assert set(connector.get_blob_states()) == {"h=10/PT1H.json"}

    storage.append("h=10/PT1H.json", json_lines(c))
    assert await collect(connector) == serialized(c)


@pytest.mark.asyncio
async def test_azure_key_vault_get_most_recent_blobs(connector: AzureKeyVaultConnector, storage: FakeBlobStorage):
    """Only the blobs modified since the lower bound are listed."""
    current_date = datetime.now(timezone.utc).replace(microsecond=0)
    storage.write("blob-1", b"", modified_at=current_date)
    storage.write("blob-2", b"", modified_at=current_date + timedelta(minutes=5))
    storage.write("blob-3", b"", modified_at=current_date + timedelta(minutes=7))

    blobs = [
        blob.name async for blob in connector.get_most_recent_blobs(lower_bound=current_date + timedelta(minutes=2))
    ]

    assert blobs == ["blob-2", "blob-3"]


@pytest.mark.parametrize(
    "data,expected",
    [
        ('{"records": [{"id": 1}, {"id": 2}]}', ['{"id":1}', '{"id":2}']),
        ('{\n  "records": [\n    {"id": 1},\n    {"id": 2}\n  ]\n}\n', ['{"id":1}', '{"id":2}']),
        ('{"id": 1}\n', ['{"id":1}']),
        ('{"id": 1}\n{"id": 2}\n\n{"records": [{"id": 3}]}', ['{"id":1}', '{"id":2}', '{"id":3}']),
        ("", []),
    ],
    ids=["records document", "pretty-printed document", "single line", "lines", "empty"],
)
def test_azure_key_vault_filter_blob_data(connector: AzureKeyVaultConnector, data: str, expected: list[str]):
    """`filter_blob_data` gives the events of a whole blob."""
    assert connector.filter_blob_data(data) == expected
    connector.log.assert_not_called()


def test_azure_key_vault_filter_blob_data_skips_invalid_lines(connector: AzureKeyVaultConnector):
    """`filter_blob_data` skips the invalid lines with a warning."""
    assert connector.filter_blob_data('{"id": 1}\n{"id":\n{"id": 2}') == ['{"id":1}', '{"id":2}']
    assert len(warnings(connector)) == 1
