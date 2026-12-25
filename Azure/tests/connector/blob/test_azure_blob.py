"""Tests related to connector."""

import gzip
from copy import copy
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import meteorjson
import pytest
from azure.storage.blob import BlobProperties
from sekoia_automation.module import Module

from connectors.blob import AzureBlobConnectorConfig, azure_blob
from connectors.blob.azure_blob import AzureBlobConnector
from tests.connector.blob import collect


@pytest.fixture
def pushed_events_ids(session_faker) -> list[str]:
    """
    Generate random list of events ids.

    Args:
        session_faker: Faker

    Returns:
        list[str]:
    """
    return [session_faker.word() for _ in range(session_faker.random.randint(1, 10))]


@pytest.fixture
def connector(
    symphony_storage,
    container_name,
    account_name,
    account_key,
    mock_push_data_to_intakes,
    session_faker,
):
    module = Module()

    config = AzureBlobConnectorConfig(
        intake_key=session_faker.word(),
        container_name=container_name,
        account_name=account_name,
        account_key=account_key,
    )

    trigger = AzureBlobConnector(
        module=module,
        data_path=symphony_storage,
    )

    # Mock the log function of trigger that requires network access to the api for reporting
    trigger.log = MagicMock()
    trigger.log_exception = MagicMock()

    trigger.push_data_to_intakes = mock_push_data_to_intakes

    trigger.configuration = config

    return trigger


@pytest.mark.asyncio
async def test_azure_blob_connector_last_event_date(connector):
    """
    Test `last_event_date`.

    Args:
        connector: AzureBlobConnector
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


class FakeBlobStorage:
    """In-memory blob storage serving byte ranges, like Azure Blob Storage."""

    def __init__(self) -> None:
        self.blobs: dict[str, BlobProperties] = {}
        self.contents: dict[str, bytes] = {}
        self.downloads: list[tuple[str, int, int]] = []

    def write(
        self, name: str, content: bytes, modified_at: datetime | None = None, created_at: datetime | None = None
    ):
        properties = self.blobs.get(name) or BlobProperties()
        properties.name = name
        properties.size = len(content)
        properties.last_modified = modified_at or datetime.now(timezone.utc)
        properties.creation_time = created_at or properties.creation_time or properties.last_modified
        self.blobs[name] = properties
        self.contents[name] = content

    def append(self, name: str, content: bytes, modified_at: datetime | None = None):
        self.write(name, self.contents[name] + content, modified_at=modified_at)

    def list_blobs(self):
        mock_list_blobs = MagicMock()
        mock_list_blobs.__aiter__.return_value = [copy(blob) for blob in self.blobs.values()]
        return mock_list_blobs

    async def download_blob_range(self, blob_name: str, offset: int, length: int) -> bytes:
        self.downloads.append((blob_name, offset, length))
        content = self.contents[blob_name]
        if offset >= len(content):
            raise ValueError("InvalidRange")

        return content[offset : offset + length]


def gzip_lines(*lines: bytes) -> bytes:
    return gzip.compress(b"".join(line + b"\n" for line in lines))


def make_lines(count: int, start: int = 0) -> list[bytes]:
    return [meteorjson.dumps({"id": index, "message": "event"}) for index in range(start, start + count)]


@pytest.fixture
def storage(connector) -> FakeBlobStorage:
    fake_storage = FakeBlobStorage()
    connector._azure_blob_storage_wrapper = fake_storage

    with connector.context as cache:
        cache["last_event_date"] = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()

    return fake_storage


def resume_offset(offset: int) -> int:
    """A blob is downloaded again from the bytes checked against the fingerprint of its reading state."""
    return max(0, offset - azure_blob.FINGERPRINT_SIZE)


def pushed_events(connector) -> list[str]:
    return [event for call in connector.push_data_to_intakes.call_args_list for event in call.kwargs["events"]]


@pytest.mark.asyncio
async def test_azure_blob_get_azure_blob_data_1(connector: AzureBlobConnector, storage, blob_content):
    """A plain blob with a single JSON document without trailing newline is forwarded."""
    storage.write("blob.json", blob_content)

    result = await collect(connector)

    assert result == [blob_content.decode("utf-8")]


@pytest.mark.asyncio
async def test_azure_blob_get_azure_blob_data_2(connector: AzureBlobConnector, storage, blob_content):
    """Empty lines are ignored."""
    storage.write("blob.json", blob_content + b"\n\n\n" + blob_content + b"\n")

    result = await collect(connector)

    assert result == [blob_content.decode("utf-8")] * 2


@pytest.mark.asyncio
async def test_azure_blob_get_azure_blob_data_3(connector: AzureBlobConnector, storage, blob_content):
    """A gzip blob is decompressed."""
    storage.write("blob.json.gz", gzip.compress(blob_content))

    result = await collect(connector)

    assert result == [blob_content.decode("utf-8")]


@pytest.mark.asyncio
async def test_azure_blob_get_azure_blob_data_4(connector: AzureBlobConnector, storage, blob_content):
    """A gzip blob with empty lines is decompressed and the empty lines are ignored."""
    storage.write(
        "blob.json.gz", gzip.compress(blob_content + b"\n\n\n\n\n\n" + blob_content + b"\n" + blob_content + b"\n")
    )

    result = await collect(connector)

    assert result == [blob_content.decode("utf-8") for _ in range(3)]


@pytest.mark.asyncio
async def test_azure_blob_growing_blob_is_not_forwarded_twice(connector: AzureBlobConnector, storage):
    """
    Azure appends lines to PT1H.json during the hour: each cycle forwards only the new lines
    and downloads only the new bytes (issue: duplicates and memory usage).
    """
    first_lines, new_lines = make_lines(3), make_lines(2, start=3)
    first_content = b"".join(line + b"\n" for line in first_lines)
    storage.write("PT1H.json", first_content)

    assert await collect(connector) == [line.decode() for line in first_lines]

    storage.append("PT1H.json", b"".join(line + b"\n" for line in new_lines))
    storage.downloads.clear()

    assert await collect(connector) == [line.decode() for line in new_lines]
    assert pushed_events(connector) == [line.decode() for line in first_lines + new_lines]
    # Only the appended bytes are downloaded
    assert [offset for _, offset, _ in storage.downloads] == [resume_offset(len(first_content))]

    # Nothing new: nothing forwarded, nothing downloaded
    storage.downloads.clear()
    assert await collect(connector) == []
    assert storage.downloads == []


@pytest.mark.asyncio
async def test_azure_blob_last_line_being_written(connector: AzureBlobConnector, storage):
    """A last line cut in the middle is forwarded once complete, and only once."""
    storage.write("PT1H.json", b'{"id": 1}\n{"id": 2, "mess')

    assert await collect(connector) == ['{"id": 1}']

    storage.append("PT1H.json", b'age": "end"}\n{"id": 3}')

    assert await collect(connector) == ['{"id": 2, "message": "end"}', '{"id": 3}']

    storage.append("PT1H.json", b'\n{"id": 4}\n')

    assert await collect(connector) == ['{"id": 4}']


@pytest.mark.asyncio
async def test_azure_blob_last_text_line_forwarded_once_blob_is_settled(connector: AzureBlobConnector, storage):
    """A last text line without newline is forwarded once the blob is no longer modified."""
    now = datetime.now(timezone.utc)
    storage.write("logs.txt", b"line 1\nline 2", modified_at=now)

    assert await collect(connector) == ["line 1"]

    # Not modified since: the blob is listed again for its pending line, forwarded once settled
    storage.blobs["logs.txt"].last_modified = now - timedelta(minutes=10)
    with connector.context as cache:
        cache["last_event_date"] = now.isoformat()

    assert await collect(connector) == ["line 2"]
    assert await collect(connector) == []


@pytest.mark.asyncio
async def test_azure_blob_large_blob_read_by_chunks_and_pushed_by_batches(
    connector: AzureBlobConnector, storage, monkeypatch
):
    """The blob is downloaded by bounded ranges and forwarded by bounded batches (issue: OOMKilled)."""
    monkeypatch.setattr(azure_blob, "READ_CHUNK_SIZE", 100)
    connector.limit_of_events_to_push = 1000
    lines = make_lines(2500)
    storage.write("PT1H.json", b"".join(line + b"\n" for line in lines))

    result = await collect(connector)

    assert result == [line.decode() for line in lines]
    assert all(length <= 100 for _, _, length in storage.downloads)
    assert [len(call.kwargs["events"]) for call in connector.push_data_to_intakes.call_args_list] == [1000, 1000, 500]


@pytest.mark.asyncio
async def test_azure_blob_large_gzip_blob_read_by_chunks_and_pushed_by_batches(
    connector: AzureBlobConnector, storage, monkeypatch
):
    """A gzip blob is downloaded, decompressed and forwarded by bounded chunks."""
    monkeypatch.setattr(azure_blob, "READ_CHUNK_SIZE", 100)
    connector.limit_of_events_to_push = 1000
    lines = make_lines(2500)
    storage.write("PT1H.json.gz", gzip_lines(*lines))

    result = await collect(connector)

    assert result == [line.decode() for line in lines]
    assert all(length <= 100 for _, _, length in storage.downloads)
    assert [len(call.kwargs["events"]) for call in connector.push_data_to_intakes.call_args_list] == [1000, 1000, 500]

    # Already forwarded and unchanged: not downloaded again
    storage.downloads.clear()
    assert await collect(connector) == []
    assert storage.downloads == []

    # Modified without a new size: only the bytes of the fingerprint are downloaded, once
    storage.blobs["PT1H.json.gz"].last_modified = datetime.now(timezone.utc)
    assert await collect(connector) == []
    assert [length for _, _, length in storage.downloads] == [azure_blob.FINGERPRINT_SIZE]
    assert await collect(connector) == []
    assert len(storage.downloads) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,encode",
    [
        ("PT1H.json", lambda lines: b"".join(l + b"\n" for l in lines)),
        ("PT1H.json.gz", lambda lines: gzip_lines(*lines)),
    ],
)
async def test_azure_blob_resume_after_failure_without_duplicates(
    connector: AzureBlobConnector, storage, name, encode
):
    """
    When the connector fails in the middle of a blob, the next cycle resumes after the last forwarded batch
    (issue: data loss when the checkpoint was only saved at the end of the cycle).
    """
    connector.limit_of_events_to_push = 10
    lines = make_lines(35)
    storage.write(name, encode(lines))

    calls = 0

    async def push_then_fail(events: list[str]) -> list[str]:
        nonlocal calls
        calls += 1
        if calls == 3:
            raise ConnectionError("intake unavailable")

        return events

    connector.push_data_to_intakes = AsyncMock(side_effect=push_then_fail)

    with pytest.raises(ConnectionError):
        await collect(connector)

    connector.push_data_to_intakes = AsyncMock(side_effect=lambda events: events)
    result = await collect(connector)

    assert result == [line.decode() for line in lines[20:]]


@pytest.mark.asyncio
async def test_azure_blob_gzip_blob_with_appended_member(connector: AzureBlobConnector, storage):
    """A gzip blob growing with a new gzip member: only the new member is downloaded and forwarded."""
    first_member = gzip_lines(b"a", b"b")
    storage.write("PT1H.json.gz", first_member)
    assert await collect(connector) == ["a", "b"]

    storage.downloads.clear()
    storage.append("PT1H.json.gz", gzip_lines(b"c"))
    assert await collect(connector) == ["c"]
    assert [offset for _, offset, _ in storage.downloads] == [resume_offset(len(first_member))]

    # The next member is read from its own offset too
    storage.downloads.clear()
    storage.append("PT1H.json.gz", gzip_lines(b"d"))
    assert await collect(connector) == ["d"]
    assert [offset for _, offset, _ in storage.downloads] == [resume_offset(len(first_member) + len(gzip_lines(b"c")))]


@pytest.mark.asyncio
async def test_azure_blob_gzip_member_without_trailing_newline(connector: AzureBlobConnector, storage):
    """A gzip member ending without newline is a complete line: the next member is not merged with it."""
    storage.write("PT1H.json.gz", gzip.compress(b'{"id": 1}'))
    assert await collect(connector) == ['{"id": 1}']

    storage.append("PT1H.json.gz", gzip.compress(b'{"id": 2}\n'))
    assert await collect(connector) == ['{"id": 2}']


@pytest.mark.asyncio
async def test_azure_blob_gzip_truncated_member_resumes_from_member_start(connector: AzureBlobConnector, storage):
    """An incomplete gzip member (blob being written) is read again from its start, skipping the forwarded lines."""
    first_member = gzip_lines(b"a")
    lines = make_lines(300)
    second_member = gzip_lines(*lines)
    storage.write("PT1H.json.gz", first_member + second_member[: len(second_member) // 2])

    forwarded = await collect(connector)
    assert forwarded[0] == "a"
    assert 0 < len(forwarded) - 1 < len(lines)
    assert forwarded[1:] == [line.decode() for line in lines[: len(forwarded) - 1]]

    storage.downloads.clear()
    storage.write("PT1H.json.gz", first_member + second_member)
    assert await collect(connector) == [line.decode() for line in lines[len(forwarded) - 1 :]]
    assert [offset for _, offset, _ in storage.downloads] == [resume_offset(len(first_member))]


@pytest.mark.asyncio
async def test_azure_blob_gzip_truncated_member_forwarded_once_blob_is_settled(connector: AzureBlobConnector, storage):
    """
    A gzip blob whose last member is never completed (writer crashed) is not downloaded again at every cycle:
    once the blob is settled, the partial last line is forwarded and the blob is read again only if modified.
    """
    now = datetime.now(timezone.utc)
    first_member = gzip_lines(b"a")
    second_member = gzip.compress(b"b\nc\npartial")
    content = first_member + second_member[:-8]  # without the gzip trailer: the member is never completed
    storage.write("PT1H.json.gz", content, modified_at=now)

    # Still being written: the partial line is kept for the next cycle
    assert await collect(connector) == ["a", "b", "c"]

    storage.blobs["PT1H.json.gz"].last_modified = now - timedelta(minutes=10)
    with connector.context as cache:
        cache["last_event_date"] = now.isoformat()

    assert await collect(connector) == ["partial"]

    # The blob is not modified since: it is not downloaded again
    storage.downloads.clear()
    assert await collect(connector) == []
    assert storage.downloads == []

    # The member is finally completed: its last line is forwarded again, complete
    storage.write("PT1H.json.gz", first_member + second_member)
    assert await collect(connector) == ["partial"]
    assert await collect(connector) == []


@pytest.mark.asyncio
async def test_azure_blob_gzip_zero_padding_is_skipped(connector: AzureBlobConnector, storage):
    """Zero bytes after a gzip member are skipped, and a member appended after them is read from its offset."""
    padded = gzip_lines(b"a") + b"\x00" * 8
    storage.write("PT1H.json.gz", padded)
    assert await collect(connector) == ["a"]
    connector.log.assert_not_called()

    storage.downloads.clear()
    storage.append("PT1H.json.gz", gzip_lines(b"b"))
    assert await collect(connector) == ["b"]
    assert [offset for _, offset, _ in storage.downloads] == [resume_offset(len(padded))]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "content",
    [
        gzip_lines(b"a") + b"not gzip at all",
        gzip_lines(b"a")[:-12] + b"\xff" * 12,
    ],
    ids=["garbage after a member", "corrupted member"],
)
async def test_azure_blob_corrupted_gzip_blob_does_not_block_the_cycle(
    connector: AzureBlobConnector, storage, content
):
    """A corrupted gzip blob is reported and skipped: the other blobs are still forwarded, nothing is retried."""
    storage.write("0-corrupted.json.gz", content)
    storage.write("1-other.json", b"b\n")

    assert "b" in await collect(connector)
    assert connector.log.call_args.kwargs["level"] == "error"
    assert "0-corrupted.json.gz" in connector.log.call_args.kwargs["message"]

    # Not read again until it changes
    storage.downloads.clear()
    assert await collect(connector) == []
    assert storage.downloads == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,encode",
    [
        ("PT1H.json", lambda lines: b"".join(l + b"\n" for l in lines)),
        ("PT1H.json.gz", lambda lines: gzip_lines(*lines)),
    ],
)
async def test_azure_blob_appended_within_the_checkpoint_second(connector: AzureBlobConnector, storage, name, encode):
    """
    A blob appended within the same second as the checkpoint (Azure gives last_modified to the second) is
    listed again, and only its new lines are forwarded.
    """
    modified_at = datetime.now(timezone.utc).replace(microsecond=0)
    storage.write(name, encode([b"a", b"b"]), modified_at=modified_at)
    assert await collect(connector) == ["a", "b"]

    storage.append(name, encode([b"c"]), modified_at=modified_at)
    assert await collect(connector) == ["c"]

    # Unchanged: nothing is downloaded nor forwarded
    storage.downloads.clear()
    assert await collect(connector) == []
    assert storage.downloads == []


@pytest.mark.asyncio
async def test_azure_blob_empty_blob_filled_within_the_checkpoint_second(connector: AzureBlobConnector, storage):
    """An empty blob, filled within the same second as the checkpoint, is read."""
    modified_at = datetime.now(timezone.utc).replace(microsecond=0)
    storage.write("PT1H.json", b"", modified_at=modified_at)
    assert await collect(connector) == []

    storage.write("PT1H.json", b"a\nb\n", modified_at=modified_at)
    assert await collect(connector) == ["a", "b"]


@pytest.mark.asyncio
async def test_azure_blob_interrupted_gzip_blob_older_than_the_window_is_resumed(
    connector: AzureBlobConnector, storage
):
    """A gzip blob partially read, whose last_modified fell behind the one-hour window, is still resumed."""
    connector.limit_of_events_to_push = 10
    lines = make_lines(25)
    storage.write("PT1H.json.gz", gzip_lines(*lines))

    connector.push_data_to_intakes = AsyncMock(side_effect=[lines[:10], ConnectionError("intake unavailable")])
    with pytest.raises(ConnectionError):
        await collect(connector)

    with connector.context as cache:
        cache["last_event_date"] = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    storage.blobs["PT1H.json.gz"].last_modified = datetime.now(timezone.utc) - timedelta(hours=2)

    connector.push_data_to_intakes = AsyncMock(side_effect=lambda events: events)
    assert await collect(connector) == [line.decode() for line in lines[10:]]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,encode",
    [
        ("0-invalid.json", lambda content: content),
        ("0-invalid.json.gz", lambda content: gzip.compress(content)),
    ],
)
async def test_azure_blob_invalid_utf8_does_not_block_the_cycle(connector: AzureBlobConnector, storage, name, encode):
    """A line with invalid UTF-8 bytes is forwarded with replacement characters: the other blobs are still read."""
    storage.write(name, encode(b'{"user": "caf\xe9"}\n'))
    storage.write("1-other.json", b"b\n")

    assert await collect(connector) == ['{"user": "caf\ufffd"}', "b"]

    # Not forwarded again
    assert await collect(connector) == []


@pytest.mark.asyncio
async def test_azure_blob_gzip_members_without_newline_are_pushed_by_batches(connector: AzureBlobConnector, storage):
    """Many gzip members, each ending without newline, are forwarded by bounded batches with a checkpoint."""
    connector.limit_of_events_to_push = 10
    lines = make_lines(25)
    members = [gzip.compress(line) for line in lines]
    storage.write("PT1H.json.gz", b"".join(members))

    connector.push_data_to_intakes = AsyncMock(side_effect=[lines[:10], ConnectionError("intake unavailable")])
    with pytest.raises(ConnectionError):
        await collect(connector)

    assert [len(call.kwargs["events"]) for call in connector.push_data_to_intakes.call_args_list] == [10, 10]
    assert connector.get_blob_states()["PT1H.json.gz"]["offset"] == sum(len(member) for member in members[:10])

    connector.push_data_to_intakes = AsyncMock(side_effect=lambda events: events)
    assert await collect(connector) == [line.decode() for line in lines[10:]]


@pytest.mark.asyncio
async def test_azure_blob_unfinished_old_blob_keeps_its_state(connector: AzureBlobConnector, storage):
    """
    A blob older than the retention, still being read (after a long outage), keeps its reading state:
    a failure in the middle of it does not lose its remaining events.
    """
    connector.limit_of_events_to_push = 10
    lines = make_lines(35)
    storage.write("PT1H.json", b"".join(line + b"\n" for line in lines))

    connector.push_data_to_intakes = AsyncMock(side_effect=[lines[:10], ConnectionError("intake unavailable")])
    with pytest.raises(ConnectionError):
        await collect(connector)

    # Long outage: the blob is now older than the retention and outside the one-hour window
    old = datetime.now(timezone.utc) - timedelta(days=8)
    storage.blobs["PT1H.json"].last_modified = old
    storage.blobs["PT1H.json"].creation_time = old
    with connector.context as cache:
        cache["blobs"]["PT1H.json"]["created"] = old.isoformat()
        cache["last_event_date"] = datetime.now(timezone.utc).isoformat()

    connector.push_data_to_intakes = AsyncMock(side_effect=[lines[10:20], ConnectionError("intake unavailable")])
    with pytest.raises(ConnectionError):
        await collect(connector)

    connector.push_data_to_intakes = AsyncMock(side_effect=lambda events: events)
    assert await collect(connector) == [line.decode() for line in lines[20:]]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,encode",
    [
        ("PT1H.json", lambda lines: b"".join(l + b"\n" for l in lines)),
        ("PT1H.json.gz", lambda lines: gzip_lines(*lines)),
    ],
)
@pytest.mark.parametrize("new_lines", [[b"c", b"d"], [b"c", b"d", b"e"]], ids=["same size", "larger"])
async def test_azure_blob_overwritten_blob_is_read_from_start(
    connector: AzureBlobConnector, storage, name, encode, new_lines
):
    """
    A blob overwritten with another content, of the same size or larger and with the same creation time,
    is read again from its start (and not from the offset of the previous content).
    """
    storage.write(name, encode([b"a", b"b"]))
    assert await collect(connector) == ["a", "b"]

    storage.write(name, encode(new_lines))
    assert await collect(connector) == [line.decode() for line in new_lines]

    # Not forwarded again
    assert await collect(connector) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("new_count", [35, 5], ids=["as many lines", "less lines"])
async def test_azure_blob_gzip_blob_overwritten_after_a_partial_read(
    connector: AzureBlobConnector, storage, new_count
):
    """
    A gzip blob read partially (failure after its first batch), then overwritten with another content,
    is read again from its start: the lines of the new content are not skipped.
    """
    connector.limit_of_events_to_push = 10
    lines = make_lines(35)
    storage.write("PT1H.json.gz", gzip_lines(*lines))

    connector.push_data_to_intakes = AsyncMock(side_effect=[lines[:10], ConnectionError("intake unavailable")])
    with pytest.raises(ConnectionError):
        await collect(connector)
    assert connector.get_blob_states()["PT1H.json.gz"]["lines"] == 10

    new_lines = make_lines(new_count, start=100)
    storage.write("PT1H.json.gz", gzip_lines(*new_lines))

    connector.push_data_to_intakes = AsyncMock(side_effect=lambda events: events)
    assert await collect(connector) == [line.decode() for line in new_lines]
    assert await collect(connector) == []


@pytest.mark.asyncio
async def test_azure_blob_gzip_state_without_checksum_is_resumed(connector: AzureBlobConnector, storage):
    """A reading state of a gzip blob saved without checksum is resumed after its lines already forwarded."""
    connector.limit_of_events_to_push = 10
    lines = make_lines(35)
    storage.write("PT1H.json.gz", gzip_lines(*lines))

    connector.push_data_to_intakes = AsyncMock(side_effect=[lines[:10], ConnectionError("intake unavailable")])
    with pytest.raises(ConnectionError):
        await collect(connector)
    with connector.context as cache:
        del cache["blobs"]["PT1H.json.gz"]["checksum"]

    connector.push_data_to_intakes = AsyncMock(side_effect=lambda events: events)
    assert await collect(connector) == [line.decode() for line in lines[10:]]


@pytest.mark.asyncio
async def test_azure_blob_overwritten_with_another_compression(connector: AzureBlobConnector, storage):
    """A plain blob overwritten with a larger gzip content is detected as gzip again."""
    storage.write("PT1H.json", b"a\n")
    assert await collect(connector) == ["a"]

    storage.write("PT1H.json", gzip_lines(b"b", b"c"))
    assert await collect(connector) == ["b", "c"]


@pytest.mark.asyncio
async def test_azure_blob_state_without_fingerprint_is_resumed(connector: AzureBlobConnector, storage):
    """A reading state saved without fingerprint is resumed from its offset."""
    storage.write("PT1H.json", b"a\nb\n")
    assert await collect(connector) == ["a", "b"]
    with connector.context as cache:
        del cache["blobs"]["PT1H.json"]["tail"]

    storage.append("PT1H.json", b"c\n")
    assert await collect(connector) == ["c"]
    assert "tail" in connector.get_blob_states()["PT1H.json"]


@pytest.mark.asyncio
async def test_azure_blob_recreated_blob_is_read_from_start(connector: AzureBlobConnector, storage):
    """A blob deleted and created again with the same name is read from the start."""
    storage.write("PT1H.json", b"a\nb\n")
    assert await collect(connector) == ["a", "b"]

    storage.write("PT1H.json", b"c\nd\ne\n", created_at=datetime.now(timezone.utc) + timedelta(seconds=1))
    assert await collect(connector) == ["c", "d", "e"]


@pytest.mark.asyncio
async def test_azure_blob_old_blob_states_are_forgotten(connector: AzureBlobConnector, storage):
    """The reading state of blobs not modified for a long time is removed from the context."""
    old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    with connector.context as cache:
        cache["blobs"] = {
            "old.json": {"created": old, "compressed": False, "offset": 10, "lines": 0, "last_modified": old}
        }

    storage.write("PT1H.json", b"a\n")
    await collect(connector)

    assert set(connector.get_blob_states()) == {"PT1H.json"}


@pytest.mark.asyncio
async def test_azure_blob_idle_blob_appended_is_not_forwarded_twice(connector: AzureBlobConnector, storage):
    """A blob appended after hours without modification keeps its reading state: only the new lines are forwarded."""
    storage.write("idle.json", b"a\nb\n")
    assert await collect(connector) == ["a", "b"]

    # The blob was read 7 hours ago
    idle = datetime.now(timezone.utc) - timedelta(hours=7)
    storage.blobs["idle.json"].last_modified = idle
    with connector.context as cache:
        cache["blobs"]["idle.json"]["last_modified"] = idle.isoformat()

    # Other blobs are read in the meantime
    storage.write("PT1H.json", b"x\n")
    assert await collect(connector) == ["x"]

    storage.append("idle.json", b"c\n")
    assert await collect(connector) == ["c"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,encode",
    [
        ("PT1H.json", lambda content: content),
        ("PT1H.json.gz", gzip.compress),
    ],
)
async def test_azure_blob_too_long_line_is_skipped(connector: AzureBlobConnector, storage, monkeypatch, name, encode):
    """A line longer than the maximum size is skipped, and the lines around it are forwarded once."""
    monkeypatch.setattr(azure_blob, "READ_CHUNK_SIZE", 128)
    monkeypatch.setattr(azure_blob, "MAX_LINE_SIZE", 100)
    connector.log = MagicMock()

    storage.write(name, encode(b"a\n" + b"x" * 1000 + b"\nb\n"))
    assert await collect(connector) == ["a", "b"]
    assert [call.kwargs["level"] for call in connector.log.call_args_list] == ["warning"]

    storage.append(name, encode(b"c\n"))
    assert await collect(connector) == ["c"]
    assert pushed_events(connector) == ["a", "b", "c"]


@pytest.mark.asyncio
async def test_azure_blob_too_long_last_line_is_skipped_once_settled(
    connector: AzureBlobConnector, storage, monkeypatch
):
    """A too long last line without newline is skipped once the blob is no longer modified."""
    monkeypatch.setattr(azure_blob, "MAX_LINE_SIZE", 100)
    now = datetime.now(timezone.utc)
    storage.write("logs.txt", b"a\n" + b"x" * 1000, modified_at=now)

    assert await collect(connector) == ["a"]
    assert connector.get_blob_states()["logs.txt"]["offset"] == 2

    storage.blobs["logs.txt"].last_modified = now - timedelta(minutes=10)
    with connector.context as cache:
        cache["last_event_date"] = now.isoformat()

    assert await collect(connector) == []
    assert connector.get_blob_states()["logs.txt"]["offset"] == 1002

    storage.append("logs.txt", b"\nb\n")
    assert await collect(connector) == ["b"]


@pytest.mark.asyncio
async def test_azure_blob_get_most_recent_blob(
    connector: AzureBlobConnector, session_faker, symphony_storage, blob_content, pushed_events_ids
):
    """
    Test AzureBlobConnector get events.

    Args:
        connector: AzureBlobConnector
        session_faker: Faker
        symphony_storage: str
        blob_content: bytes
        pushed_events_ids: list[str]
    """
    current_date = datetime.now(timezone.utc).replace(microsecond=0)

    # Try to put last event date higher to be 1 day ahead of the log file date
    with connector.context as cache:
        cache["last_event_date"] = (current_date - timedelta(days=1)).isoformat()

    azure_blob_storage_wrapper = MagicMock()

    properties1 = BlobProperties()
    properties1.last_modified = current_date
    properties1.name = session_faker.word()

    properties2 = BlobProperties()
    properties2.last_modified = current_date + timedelta(minutes=5)
    properties2.name = session_faker.word()

    properties3 = BlobProperties()
    properties3.last_modified = current_date + timedelta(minutes=7)
    properties3.name = session_faker.word()

    expected_blobs = [properties1, properties2, properties3]

    mock_list_blobs = MagicMock()
    mock_list_blobs.__aiter__.return_value = expected_blobs

    azure_blob_storage_wrapper.list_blobs.return_value = mock_list_blobs

    connector._azure_blob_storage_wrapper = azure_blob_storage_wrapper

    blobs_list = [n async for n in connector.get_most_recent_blobs(lower_bound=current_date + timedelta(minutes=2))]

    assert blobs_list == [properties2, properties3]


@pytest.mark.asyncio
async def test_azure_blob_append_in_the_same_second_is_read(connector: AzureBlobConnector, storage):
    """
    `last_modified` has a one-second resolution: lines appended in the same second as the previous cycle
    don't move `last_modified` past the last event date, but the blob is read again because it grew.
    """
    modified_at = datetime.now(timezone.utc).replace(microsecond=0)
    storage.write("PT1H.json", b"a\nb\n", modified_at=modified_at)
    assert await collect(connector) == ["a", "b"]

    storage.append("PT1H.json", b"c\n", modified_at=modified_at)
    assert await collect(connector) == ["c"]
