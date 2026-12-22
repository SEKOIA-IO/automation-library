"""Tests of the collection cycle shared by the Azure Blob connectors: events lag and errors."""

import asyncio
import gzip
from datetime import datetime, timedelta, timezone
from gzip import BadGzipFile
from pathlib import Path
from typing import AsyncGenerator
from unittest.mock import MagicMock, patch
from uuid import uuid4

import aiohttp
import pytest
from azure.core.exceptions import HttpResponseError, ResourceNotFoundError, ServiceResponseError
from azure.storage.blob import BlobProperties
from prometheus_client import REGISTRY
from sekoia_automation.module import Module

from connectors.blob import AbstractAzureBlobConnector, AzureBlobConnectorConfig
from connectors.blob.azure_blob import AzureBlobConnector
from tests.connector.blob import collect
from tests.connector.blob.test_azure_blob import FakeBlobStorage

# Tolerance, in seconds, on the measured lag
TOLERANCE = 5


class LinesConnector(AbstractAzureBlobConnector):
    """Minimal connector: one event per non-empty line, a line `boom` can't be parsed."""

    name = "LinesConnector"

    def filter_blob_data(self, data: str) -> list[str]:
        lines = [line for line in data.split("\n") if line != ""]
        if "boom" in lines:
            raise ValueError("unexpected line")

        return lines


class FakeWrapper:
    """In-memory blob storage downloading whole blobs."""

    def __init__(self) -> None:
        self.blobs: dict[str, BlobProperties] = {}
        self.contents: dict[str, bytes] = {}
        # Errors raised when downloading a blob
        self.errors: dict[str, BaseException] = {}

    def write(self, name: str, content: bytes, age: timedelta) -> BlobProperties:
        blob = BlobProperties()
        blob.name = name
        blob.size = len(content)
        # Azure gives last_modified to the second
        blob.last_modified = (datetime.now(timezone.utc) - age).replace(microsecond=0)
        blob.creation_time = blob.last_modified
        self.blobs[name] = blob
        self.contents[name] = content
        return blob

    async def list_blobs(self) -> AsyncGenerator[BlobProperties, None]:
        for blob in list(self.blobs.values()):
            yield blob

    async def download_blob(self, blob_name: str, download: bool = True) -> tuple[None, bytes]:
        if blob_name in self.errors:
            raise self.errors[blob_name]

        return None, self.contents[blob_name]


class FileWrapper(FakeWrapper):
    """In-memory blob storage downloading whole blobs to temporary files."""

    def __init__(self, directory: Path) -> None:
        super().__init__()
        self.directory = directory
        self.files: list[Path] = []

    async def download_blob(self, blob_name: str, download: bool = True) -> tuple[str, None]:  # type: ignore[override]
        path = self.directory / f"download-{len(self.files)}"
        path.write_bytes(self.contents[blob_name])
        self.files.append(path)
        return str(path), None


def lag_of(intake_key: str) -> float | None:
    return REGISTRY.get_sample_value("symphony_module_common_events_lags", {"intake_key": intake_key})


def age_of(blob: BlobProperties) -> float:
    return (datetime.now(timezone.utc) - blob.last_modified).total_seconds()


def checkpoint_of(connector: AbstractAzureBlobConnector) -> str | None:
    with connector.context as cache:
        return cache.get("last_event_date")


def make_connector(cls, symphony_storage, push) -> AbstractAzureBlobConnector:
    connector = cls(module=Module(), data_path=symphony_storage)
    connector.configuration = AzureBlobConnectorConfig(
        # A distinct intake key per test isolates the value of the gauge
        intake_key=f"blob-loop-{uuid4()}",
        container_name="container",
        account_name="account",
        account_key="key",
    )
    connector.log = MagicMock()
    connector.log_exception = MagicMock()
    connector.push_data_to_intakes = push
    return connector


@pytest.fixture
def storage() -> FakeWrapper:
    return FakeWrapper()


@pytest.fixture
def connector(symphony_storage, mock_push_data_to_intakes, storage):
    connector = make_connector(LinesConnector, symphony_storage, mock_push_data_to_intakes)
    connector._azure_blob_storage_wrapper = storage
    return connector


@pytest.mark.asyncio
async def test_first_cycle_lag_from_the_newest_blob_with_events(connector, storage):
    """The lag is set from the first cycle: now - last modification of the most recent blob with events."""
    storage.write("old.log", b"a1\na2\n", age=timedelta(minutes=40))
    newest = storage.write("new.log", b"b1\n", age=timedelta(minutes=20))
    intake_key = connector.configuration.intake_key
    assert lag_of(intake_key) is None

    assert await collect(connector) == ["a1", "a2", "b1"]

    assert lag_of(intake_key) == pytest.approx(age_of(newest), abs=TOLERANCE)


@pytest.mark.asyncio
async def test_blob_without_events_does_not_count_in_the_lag(connector, storage):
    """A more recent blob without events (only empty lines) is not the date of the last event."""
    with_events = storage.write("with_events.log", b"a1\n", age=timedelta(minutes=20))
    without_events = storage.write("without_events.log", b"\n\n", age=timedelta(minutes=2))

    assert await collect(connector) == ["a1"]

    assert lag_of(connector.configuration.intake_key) == pytest.approx(age_of(with_events), abs=TOLERANCE)
    # The checkpoint still moves after the blob without events
    assert checkpoint_of(connector) == without_events.last_modified.isoformat()


@pytest.mark.asyncio
async def test_idle_cycle_after_events_sets_the_lag_to_zero(connector, storage):
    storage.write("blob.log", b"a1\n", age=timedelta(minutes=20))
    intake_key = connector.configuration.intake_key

    assert await collect(connector) == ["a1"]
    assert lag_of(intake_key) == pytest.approx(20 * 60, abs=TOLERANCE)

    # Nothing new
    assert await collect(connector) == []
    assert lag_of(intake_key) == 0


@pytest.mark.asyncio
async def test_failed_push_leaves_the_lag_and_the_checkpoint_unchanged(connector, storage):
    storage.write("first.log", b"a1\n", age=timedelta(minutes=20))
    intake_key = connector.configuration.intake_key

    assert await collect(connector) == ["a1"]
    lag, checkpoint = lag_of(intake_key), checkpoint_of(connector)
    assert lag == pytest.approx(20 * 60, abs=TOLERANCE)

    # The push fails while the blob is being read (a batch is full): it fails the cycle, it does not skip the blob
    storage.write("second.log", b"b1\nb2\n", age=timedelta(minutes=5))
    connector.limit_of_events_to_push = 1
    connector.push_data_to_intakes.side_effect = ConnectionError("intake unavailable")

    with pytest.raises(ConnectionError):
        await connector.get_azure_blob_data()

    assert lag_of(intake_key) == lag
    assert checkpoint_of(connector) == checkpoint
    assert not any(call.kwargs.get("level") == "error" for call in connector.log.call_args_list)


@pytest.mark.asyncio
async def test_blob_that_cannot_be_read_is_skipped(connector, storage):
    """A blob that raises while being read is logged and skipped: the other blobs are forwarded."""
    storage.write("before.log", b"a1\na2\n", age=timedelta(minutes=30))
    storage.write("broken.log", b"x1\nboom\n", age=timedelta(minutes=20))
    last = storage.write("after.log", b"c1\n", age=timedelta(minutes=10))

    assert await collect(connector) == ["a1", "a2", "c1"]

    error_logs = [
        call.kwargs["message"] for call in connector.log.call_args_list if call.kwargs.get("level") == "error"
    ]
    assert len(error_logs) == 1
    assert "broken.log" in error_logs[0]
    assert "ValueError" in error_logs[0]
    # The cycle succeeded
    assert checkpoint_of(connector) == last.last_modified.isoformat()
    assert lag_of(connector.configuration.intake_key) == pytest.approx(age_of(last), abs=TOLERANCE)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        ServiceResponseError("connection reset"),
        HttpResponseError("server busy"),
        aiohttp.ClientPayloadError("response payload is not completed"),
        TimeoutError(),
        MemoryError(),
    ],
)
async def test_transient_error_while_reading_a_blob_fails_the_cycle(connector, storage, error):
    """
    A network or service error is not a reason to skip the blob, whose events would be lost if it is not modified
    anymore: the cycle fails, the checkpoint doesn't move and the blob is read again by the next cycle.
    """
    storage.write("before.log", b"a1\n", age=timedelta(minutes=30))
    storage.write("blob.log", b"b1\n", age=timedelta(minutes=20))
    storage.errors["blob.log"] = error

    with pytest.raises(type(error)):
        await connector.get_azure_blob_data()

    assert checkpoint_of(connector) is None
    assert lag_of(connector.configuration.intake_key) is None
    assert not any(call.kwargs.get("level") == "error" for call in connector.log.call_args_list)

    # The error is gone: nothing was lost
    del storage.errors["blob.log"]
    assert await collect(connector) == ["a1", "b1"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error,level",
    [
        (ResourceNotFoundError("The specified blob does not exist."), "warning"),
        (BadGzipFile("Not a gzipped file"), "error"),
    ],
)
async def test_blob_deleted_or_corrupted_is_skipped(connector, storage, error, level):
    """A deleted blob, or a content that can't be decoded, would fail every cycle: the blob is skipped."""
    storage.write("before.log", b"a1\n", age=timedelta(minutes=30))
    storage.write("blob.log", b"b1\n", age=timedelta(minutes=20))
    last = storage.write("after.log", b"c1\n", age=timedelta(minutes=10))
    storage.errors["blob.log"] = error

    assert await collect(connector) == ["a1", "c1"]

    logs = [call.kwargs["message"] for call in connector.log.call_args_list if call.kwargs.get("level") == level]
    assert len(logs) == 1
    assert "blob.log" in logs[0]
    assert checkpoint_of(connector) == last.last_modified.isoformat()


@pytest.mark.asyncio
async def test_cancellation_while_reading_a_blob_is_not_swallowed(connector, storage):
    storage.write("blob.log", b"a1\n", age=timedelta(minutes=10))
    storage.errors["blob.log"] = asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await connector.get_azure_blob_data()

    connector.push_data_to_intakes.assert_not_called()


@pytest.mark.asyncio
async def test_azure_blob_pending_blob_lag_is_not_capped_to_one_hour(symphony_storage, mock_push_data_to_intakes):
    """
    The last line of a known blob, pending until the blob settles, is forwarded 3 hours after the blob was last
    modified (e.g. after an outage): the lag is 3 hours, not the one hour of the lookback.
    """
    connector = make_connector(AzureBlobConnector, symphony_storage, mock_push_data_to_intakes)
    storage = FakeBlobStorage()
    connector._azure_blob_storage_wrapper = storage
    intake_key = connector.configuration.intake_key

    storage.write("logs.txt", b"line 1\nline 2", modified_at=datetime.now(timezone.utc).replace(microsecond=0))
    assert await collect(connector) == ["line 1"]
    assert lag_of(intake_key) == pytest.approx(0, abs=TOLERANCE)

    # Not modified since 3 hours: the blob is listed again for its pending line, forwarded now that it is settled
    storage.blobs["logs.txt"].last_modified = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=3)

    assert await collect(connector) == ["line 2"]
    assert lag_of(intake_key) == pytest.approx(3 * 3600, abs=TOLERANCE)


def test_run_pauses_after_a_failed_cycle_then_retries(connector, storage):
    """
    A failed cycle is logged to the API and retried after the polling interval (not in a busy loop): the events
    of the blob are forwarded by the next cycle.
    """
    storage.write("blob.log", b"a1\n", age=timedelta(minutes=20))
    error = ServiceResponseError("connection reset")
    storage.errors["blob.log"] = error

    def sleep(seconds: float) -> None:
        # The error is gone after the pause, the connector stops at the first idle cycle
        if "blob.log" in storage.errors:
            del storage.errors["blob.log"]
        else:
            connector._stop_event.set()

    # run() uses the event loop of the thread, as when the connector is started
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        with patch("connectors.blob.time.sleep", side_effect=sleep) as mocked_sleep:
            connector.run()
    finally:
        asyncio.set_event_loop(None)
        loop.close()

    connector.log_exception.assert_called_once_with(error, message="Failed to collect the Azure blobs")
    frequency = connector.configuration.frequency
    # After the failed cycle, then after the idle cycle that follows the successful one
    assert [call.args for call in mocked_sleep.call_args_list] == [(frequency,), (frequency,)]
    assert [event for call in connector.push_data_to_intakes.call_args_list for event in call.kwargs["events"]] == [
        "a1"
    ]


@pytest.mark.asyncio
async def test_blob_downloaded_to_a_file_is_read_then_deleted(symphony_storage, mock_push_data_to_intakes, tmp_path):
    """A blob downloaded to a temporary file, plain or gzip compressed, is read, then the file is deleted."""
    storage = FileWrapper(tmp_path)
    connector = make_connector(LinesConnector, symphony_storage, mock_push_data_to_intakes)
    connector._azure_blob_storage_wrapper = storage

    storage.write("plain.log", b"a1\na2\n", age=timedelta(minutes=20))
    storage.write("compressed.log.gz", gzip.compress(b"b1\n"), age=timedelta(minutes=10))

    assert await collect(connector) == ["a1", "a2", "b1"]

    assert len(storage.files) == 2
    assert not any(path.exists() for path in storage.files)
