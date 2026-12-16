"""Tests related to connector."""

import json
import os
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from posixpath import join as urljoin
from shutil import rmtree
from tempfile import mkdtemp
from typing import Callable
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aioresponses import aioresponses
from sekoia_automation import constants

from client.schemas.log_file import EventLogFile, SalesforceEventLogFilesResponse
from client.token_refresher import RefreshTokenException
from salesforce import SalesforceModule
from salesforce.connector import SalesforceConnector, SalesforceConnectorConfig
from salesforce.models import SalesforceModuleConfig


@pytest.fixture
def symphony_storage() -> str:
    """
    Fixture for symphony temporary storage.

    Yields:
        str:
    """
    original_storage = constants.DATA_STORAGE
    constants.DATA_STORAGE = mkdtemp()

    yield constants.DATA_STORAGE

    rmtree(constants.DATA_STORAGE)
    constants.SYMPHONY_STORAGE = original_storage


@pytest.fixture
def client_id(session_faker) -> str:
    """
    Generate random client_id.

    Args:
        session_faker: Faker

    Returns:
        str:
    """
    return session_faker.word()


@pytest.fixture
def client_secret(session_faker) -> str:
    """
    Generate random client_secret.

    Args:
        session_faker: Faker

    Returns:
        str:
    """
    return session_faker.word() + session_faker.word()


@pytest.fixture
def salesforce_url(session_faker) -> str:
    """
    Generate random uri.

    Args:
        session_faker: Faker

    Returns:
        str:
    """
    return session_faker.uri()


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
def connector(symphony_storage, client_id, client_secret, salesforce_url, pushed_events_ids, session_faker):
    module = SalesforceModule()
    config = SalesforceConnectorConfig(
        intake_key=session_faker.word(),
    )
    trigger = SalesforceConnector(
        module=module,
        data_path=symphony_storage,
    )

    # Mock the log function of trigger that requires network access to the api for reporting
    trigger.log = MagicMock()
    trigger.log_exception = MagicMock()

    # Mock the push_events_to_intakes function
    trigger.push_data_to_intakes = AsyncMock(return_value=pushed_events_ids)

    trigger.module.configuration = SalesforceModuleConfig(
        client_id=client_id, client_secret=client_secret, base_url=salesforce_url
    )

    trigger.configuration = config

    return trigger


@pytest.mark.asyncio
async def test_salesforce_connector_stepper_new(connector):
    """
    Test stepper creation when no cache exists.

    Args:
        connector: SalesforceConnector
    """
    # Clear cache
    with connector.context as cache:
        cache.clear()

    stepper = connector.stepper
    assert stepper is not None
    assert stepper.connector == connector


@pytest.mark.asyncio
async def test_salesforce_connector_stepper_cached(connector):
    """
    Test stepper instance is cached and reused.

    Args:
        connector: SalesforceConnector
    """
    # Clear cache and _stepper
    with connector.context as cache:
        cache.clear()
    connector._stepper = None

    stepper1 = connector.stepper
    stepper2 = connector.stepper

    assert stepper1 is stepper2
    assert connector._stepper is stepper1


@pytest.mark.asyncio
async def test_salesforce_connector_stepper_from_cache(connector):
    """
    Test stepper recovery from cache.

    Args:
        connector: SalesforceConnector
    """
    cached_date = datetime.now(timezone.utc) - timedelta(hours=2)
    with connector.context as cache:
        cache["last_event_date"] = cached_date.isoformat()

    stepper = connector.stepper
    # Start should be the cached date
    assert stepper.start == cached_date


@pytest.mark.asyncio
async def test_salesforce_connector_stepper_max_history(connector):
    """
    Test stepper enforces 30-day max history.

    Args:
        connector: SalesforceConnector
    """
    old_date = datetime.now(timezone.utc) - timedelta(days=60)
    with connector.context as cache:
        cache["last_event_date"] = old_date.isoformat()

    stepper = connector.stepper
    max_history_date = datetime.now(timezone.utc) - timedelta(days=30)
    # Start should be capped at 30 days ago
    assert stepper.start >= max_history_date - timedelta(minutes=1)


@pytest.mark.asyncio
async def test_salesforce_connector_update_stepper(connector):
    """
    Test update_stepper saves the date to cache.

    Args:
        connector: SalesforceConnector
    """
    recent_date = datetime.now(timezone.utc)
    connector.update_stepper(recent_date)

    with connector.context as cache:
        assert cache["last_event_date"] == recent_date.isoformat()


@pytest.mark.asyncio
async def test_log_file_cache(connector):
    """
    Test log file ID cache operations.

    Args:
        connector: SalesforceConnector
    """
    log_file_id = "test_log_file_123"

    assert not connector.is_log_file_processed(log_file_id)

    connector.mark_log_file_processed(log_file_id)
    assert connector.is_log_file_processed(log_file_id)


@pytest.mark.asyncio
async def test_log_file_cache_persistence(connector):
    """
    Test log file cache is persisted and loaded correctly.

    Args:
        connector: SalesforceConnector
    """
    # Mark some log files as processed
    connector.mark_log_file_processed("log_1")
    connector.mark_log_file_processed("log_2")

    # Save the cache
    connector._save_log_file_cache()

    # Verify it was saved to context
    with connector.context as cache:
        saved_ids = cache.get("processed_log_files", [])
        assert "log_1" in saved_ids
        assert "log_2" in saved_ids

    # Create a new cache by loading from context
    new_cache = connector._load_log_file_cache()
    assert "log_1" in new_cache
    assert "log_2" in new_cache


@pytest.mark.asyncio
async def test_log_file_cache_lru_eviction(connector):
    """
    Test that LRU cache evicts oldest entries when full.

    Args:
        connector: SalesforceConnector
    """
    # Set a small cache size for testing
    from cachetools import LRUCache

    connector.log_file_cache = LRUCache(maxsize=3)

    # Add 4 items - first one should be evicted
    connector.mark_log_file_processed("log_1")
    connector.mark_log_file_processed("log_2")
    connector.mark_log_file_processed("log_3")
    connector.mark_log_file_processed("log_4")

    # First item should have been evicted from the LRU cache
    assert "log_1" not in connector.log_file_cache
    assert connector.is_log_file_processed("log_2")
    assert connector.is_log_file_processed("log_3")
    assert connector.is_log_file_processed("log_4")

    # ... but it is still deduplicated until the end of the current window
    assert connector.is_log_file_processed("log_1")

    connector.update_stepper(datetime.now(timezone.utc))

    assert not connector.is_log_file_processed("log_1")
    assert connector.is_log_file_processed("log_4")


@pytest.mark.asyncio
async def test_salesforce_connector_salesforce_client(connector):
    """
    Test salesforce client initialization.

    Args:
        connector: SalesforceConnector
    """
    assert connector._salesforce_client is None

    client1 = connector.salesforce_client
    client2 = connector.salesforce_client

    assert client1 is client2 is connector._salesforce_client


@pytest.mark.asyncio
async def test_module_configuration(session_faker):
    """
    Test module configuration.

    Returns:
        None:
    """
    config_1 = SalesforceModuleConfig(
        client_secret=session_faker.pystr(),
        client_id=session_faker.pystr(),
        base_url=session_faker.uri(),
    )

    assert config_1.rate_limiter.max_rate == 25
    assert config_1.rate_limiter.time_period == 20

    config_2 = SalesforceModuleConfig(
        client_secret=session_faker.pystr(),
        client_id=session_faker.pystr(),
        base_url=session_faker.uri(),
        org_type="sandbox",
    )

    assert config_2.rate_limiter.max_rate == 25
    assert config_2.rate_limiter.time_period == 20

    config_3 = SalesforceModuleConfig(
        client_secret=session_faker.pystr(),
        client_id=session_faker.pystr(),
        base_url=session_faker.uri(),
        org_type="developer",
    )

    assert config_3.rate_limiter.max_rate == 5
    assert config_3.rate_limiter.time_period == 20

    config_4 = SalesforceModuleConfig(
        client_secret=session_faker.pystr(),
        client_id=session_faker.pystr(),
        base_url=session_faker.uri(),
        org_type="trial",
    )

    assert config_4.rate_limiter.max_rate == 5
    assert config_4.rate_limiter.time_period == 20

    config_5 = SalesforceModuleConfig(
        client_secret=session_faker.pystr(),
        client_id=session_faker.pystr(),
        base_url=session_faker.uri(),
        org_type=session_faker.word(),
    )

    assert config_5.rate_limiter.max_rate == 5
    assert config_5.rate_limiter.time_period == 20


@pytest.mark.asyncio
async def test_salesforce_connector_get_salesforce_events(
    connector: SalesforceConnector, session_faker, http_token, csv_content, salesforce_url, pushed_events_ids
):
    """
    Test salesforce connector get salesforce events.

    Args:
        connector: SalesforceConnector
        session_faker: Faker
        http_token: HttpToken
        csv_content: str
        salesforce_url: str
    """
    log_file_date = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=1)

    # Define time window for the test
    start_time = log_file_date - timedelta(hours=1)
    end_time = datetime.now(timezone.utc)

    event_log_file = EventLogFile(
        Id=session_faker.pystr(),
        EventType=session_faker.pystr(),
        LogFile=session_faker.pystr(),
        LogDate=log_file_date.isoformat(),
        CreatedDate=log_file_date.isoformat(),
        LogFileLength=len(csv_content.encode("utf-8")),
    )

    log_files_response_success = SalesforceEventLogFilesResponse(totalSize=1, done=True, records=[event_log_file])

    token_data = http_token.dict()
    token_data["id"] = token_data["tid"]

    with aioresponses() as mocked_responses:
        mocked_responses.post(
            urljoin(salesforce_url, "services/oauth2/token?grant_type=client_credentials"),
            status=200,
            payload=token_data,
        )

        query = connector.salesforce_client._log_files_query(
            start_from=start_time,
            end_at=end_time,
            log_type=connector.configuration.log_type,
        )
        get_log_files_url = connector.salesforce_client._request_url_with_query(query)

        log_file_response_dict = log_files_response_success.dict()
        log_file_response_dict["records"] = [token_data]

        mocked_responses.get(
            get_log_files_url,
            payload=log_files_response_success.dict(),
        )

        mocked_responses.get(
            url=urljoin(salesforce_url, event_log_file.LogFile.lstrip("/")),
            status=200,
            body=csv_content.encode("utf-8"),
            headers={"Content-Length": "{0}".format(len(csv_content.encode("utf-8")))},
        )

        result = await connector.get_salesforce_events(start_time, end_time)

        assert result == len(pushed_events_ids)
        connector.push_data_to_intakes.assert_awaited_once()
        assert len(connector.push_data_to_intakes.call_args.args[0]) == len(csv_content.splitlines()) - 1
        assert connector.is_log_file_processed(event_log_file.Id)


@pytest.mark.asyncio
async def test_salesforce_connector_get_salesforce_events_1(
    connector: SalesforceConnector, session_faker, http_token, csv_content, salesforce_url, pushed_events_ids
):
    """
    Test salesforce connector get salesforce events with large file (persisted to disk).

    Args:
        connector: SalesforceConnector
        session_faker: Faker
        http_token: HttpToken
        csv_content: str
        salesforce_url: str
    """
    current_date = datetime.now(timezone.utc).replace(microsecond=0)
    log_file_date = current_date - timedelta(days=1)

    # Define time window for the test
    start_time = log_file_date - timedelta(hours=1)
    end_time = current_date

    event_log_file = EventLogFile(
        Id=session_faker.pystr(),
        EventType=session_faker.pystr(),
        LogFile=session_faker.pystr(),
        LogDate=log_file_date.isoformat(),
        CreatedDate=log_file_date.isoformat(),
        LogFileLength=1024 * 1024 * 1024,
    )

    log_files_response_success = SalesforceEventLogFilesResponse(totalSize=1, done=True, records=[event_log_file])

    token_data = http_token.dict()
    token_data["id"] = token_data["tid"]

    with aioresponses() as mocked_responses:
        mocked_responses.post(
            urljoin(salesforce_url, "services/oauth2/token?grant_type=client_credentials"),
            status=200,
            payload=token_data,
        )

        query = connector.salesforce_client._log_files_query(
            start_from=start_time,
            end_at=end_time,
            log_type=connector.configuration.log_type,
        )
        get_log_files_url = connector.salesforce_client._request_url_with_query(query)

        log_file_response_dict = log_files_response_success.dict()
        log_file_response_dict["records"] = [token_data]

        mocked_responses.get(
            get_log_files_url,
            payload=log_files_response_success.dict(),
        )

        # We try to return too large file to process it memory at this place, putting Content-Length to 1GB
        mocked_responses.get(
            url=urljoin(salesforce_url, event_log_file.LogFile.lstrip("/")),
            status=200,
            body=csv_content.encode("utf-8"),
            headers={"Content-Length": "{0}".format(1024 * 1024 * 1024)},
        )

        result = await connector.get_salesforce_events(start_time, end_time)

        # Large files are streamed like the others: rows are pushed in batches, never one push per row
        assert result == len(pushed_events_ids)
        connector.push_data_to_intakes.assert_awaited_once()
        assert len(connector.push_data_to_intakes.call_args.args[0]) == len(csv_content.splitlines()) - 1


@pytest.mark.asyncio
async def test_salesforce_connector_get_salesforce_events_2(
    connector: SalesforceConnector, session_faker, http_token, csv_content, salesforce_url, pushed_events_ids
):
    """
    Test salesforce connector get salesforce events with daily logs.

    Args:
        connector: SalesforceConnector
        session_faker: Faker
        http_token: HttpToken
        csv_content: str
        salesforce_url: str
    """
    current_date = datetime.now(timezone.utc).replace(microsecond=0)
    log_file_date = current_date - timedelta(days=1)
    connector.configuration.fetch_daily_logs = True

    # Define time window for the test
    start_time = log_file_date - timedelta(hours=1)
    end_time = current_date

    event_log_file = EventLogFile(
        Id=session_faker.pystr(),
        EventType=session_faker.pystr(),
        LogFile=session_faker.pystr(),
        LogDate=log_file_date.isoformat(),
        CreatedDate=log_file_date.isoformat(),
        LogFileLength=1024 * 1024 * 1024,
    )

    log_files_response_success = SalesforceEventLogFilesResponse(totalSize=1, done=True, records=[event_log_file])

    token_data = http_token.dict()
    token_data["id"] = token_data["tid"]

    with aioresponses() as mocked_responses:
        mocked_responses.post(
            urljoin(salesforce_url, "services/oauth2/token?grant_type=client_credentials"),
            status=200,
            payload=token_data,
        )

        query = connector.salesforce_client._log_files_query(
            start_from=start_time,
            end_at=end_time,
            log_type=connector.configuration.log_type,
        )
        get_log_files_url = connector.salesforce_client._request_url_with_query(query)

        log_file_response_dict = log_files_response_success.dict()
        log_file_response_dict["records"] = [token_data]

        mocked_responses.get(
            get_log_files_url,
            payload=log_files_response_success.dict(),
        )

        # We try to return too large file to process it memory at this place, putting Content-Length to 1GB
        mocked_responses.get(
            url=urljoin(salesforce_url, event_log_file.LogFile.lstrip("/")),
            status=200,
            body=csv_content.encode("utf-8"),
            headers={"Content-Length": "{0}".format(1024 * 1024 * 1024)},
        )

        result = await connector.get_salesforce_events(start_time, end_time)

        # Large files are streamed like the others: rows are pushed in batches, never one push per row
        assert result == len(pushed_events_ids)
        connector.push_data_to_intakes.assert_awaited_once()
        assert len(connector.push_data_to_intakes.call_args.args[0]) == len(csv_content.splitlines()) - 1


@pytest.mark.asyncio
async def test_salesforce_connector_skips_processed_log_files(
    connector: SalesforceConnector, session_faker, http_token, csv_content, salesforce_url, pushed_events_ids
):
    """
    Test that connector skips already processed log files.

    Args:
        connector: SalesforceConnector
        session_faker: Faker
        http_token: HttpToken
        csv_content: str
        salesforce_url: str
    """
    current_date = datetime.now(timezone.utc).replace(microsecond=0)
    log_file_date = current_date - timedelta(days=1)

    # Define time window for the test
    start_time = log_file_date - timedelta(hours=1)
    end_time = current_date

    log_file_id = session_faker.pystr()

    # Mark the log file as already processed
    connector.mark_log_file_processed(log_file_id)

    event_log_file = EventLogFile(
        Id=log_file_id,
        EventType=session_faker.pystr(),
        LogFile=session_faker.pystr(),
        LogDate=log_file_date.isoformat(),
        CreatedDate=log_file_date.isoformat(),
        LogFileLength=len(csv_content.encode("utf-8")),
    )

    log_files_response_success = SalesforceEventLogFilesResponse(totalSize=1, done=True, records=[event_log_file])

    token_data = http_token.dict()
    token_data["id"] = token_data["tid"]

    with aioresponses() as mocked_responses:
        mocked_responses.post(
            urljoin(salesforce_url, "services/oauth2/token?grant_type=client_credentials"),
            status=200,
            payload=token_data,
        )

        query = connector.salesforce_client._log_files_query(
            start_from=start_time,
            end_at=end_time,
            log_type=connector.configuration.log_type,
        )
        get_log_files_url = connector.salesforce_client._request_url_with_query(query)

        mocked_responses.get(
            get_log_files_url,
            payload=log_files_response_success.dict(),
        )

        # The log file content should NOT be fetched since it's already processed
        result = await connector.get_salesforce_events(start_time, end_time)

        # Nothing forwarded since log file was skipped
        assert result == 0
        connector.push_data_to_intakes.assert_not_awaited()


def _make_window(offset_minutes: int = 0):
    """Helper to build a (start, end) time window."""
    start = datetime.now(timezone.utc) - timedelta(minutes=20 - offset_minutes)
    end = start + timedelta(minutes=10)
    return start, end


@pytest.mark.asyncio
async def test_salesforce_connector_async_run_processes_windows(connector, pushed_events_ids):
    """
    Test that async_run iterates over the stepper windows asynchronously and saves progress.

    Args:
        connector: SalesforceConnector
        pushed_events_ids: list[str]
    """
    window_1 = _make_window(0)
    window_2 = _make_window(10)

    # Replace the stepper with a controlled mock yielding two windows
    mock_stepper = MagicMock()
    mock_stepper.sleep_duration = 0
    mock_stepper.ranges.return_value = iter([window_1, window_2])
    connector._stepper = mock_stepper

    processed_windows = []

    async def fake_get_events(start, end):
        processed_windows.append((start, end))
        # Stop the connector once both windows are processed
        if len(processed_windows) >= 2:
            connector._stop_event.set()

        return len(pushed_events_ids)

    connector.get_salesforce_events = AsyncMock(side_effect=fake_get_events)
    connector.update_stepper = MagicMock()

    await connector.async_run()

    # Both windows have been processed in order
    assert processed_windows == [window_1, window_2]
    assert connector.get_salesforce_events.await_count == 2

    # Progress is saved after each window
    assert connector.update_stepper.call_count == 2
    connector.update_stepper.assert_any_call(window_1[1])
    connector.update_stepper.assert_any_call(window_2[1])


@pytest.mark.asyncio
async def test_salesforce_connector_async_run_waits_when_caught_up(connector, pushed_events_ids):
    """
    Test that async_run awaits asyncio.sleep (non-blocking) when the stepper indicates a wait.

    Args:
        connector: SalesforceConnector
        pushed_events_ids: list[str]
    """
    window = _make_window(0)

    mock_stepper = MagicMock()
    mock_stepper.sleep_duration = 5
    mock_stepper.ranges.return_value = iter([window])
    connector._stepper = mock_stepper

    async def fake_get_events(start, end):
        connector._stop_event.set()

        return len(pushed_events_ids)

    connector.get_salesforce_events = AsyncMock(side_effect=fake_get_events)
    connector.update_stepper = MagicMock()

    with patch("salesforce.connector.asyncio.sleep", new=AsyncMock()) as mock_sleep:
        await connector.async_run()

    # The wait is delegated to asyncio.sleep (non-blocking) with the stepper duration
    mock_sleep.assert_awaited_once_with(5)


@pytest.mark.asyncio
async def test_salesforce_connector_async_run_handles_refresh_token_error(connector):
    """
    Test that async_run handles RefreshTokenException with a critical log.

    Args:
        connector: SalesforceConnector
    """
    window = _make_window(0)

    mock_stepper = MagicMock()
    mock_stepper.sleep_duration = 0
    mock_stepper.ranges.return_value = iter([window])
    connector._stepper = mock_stepper

    async def fake_get_events(start, end):
        connector._stop_event.set()

        raise RefreshTokenException("invalid credentials")

    connector.get_salesforce_events = AsyncMock(side_effect=fake_get_events)

    await connector.async_run()

    connector.log.assert_any_call(
        message="Using refresh token failed. Please check the credentials",
        level="critical",
    )


@pytest.mark.asyncio
async def test_salesforce_connector_async_run_handles_generic_error(connector):
    """
    Test that async_run handles unexpected exceptions via log_exception.

    Args:
        connector: SalesforceConnector
    """
    window = _make_window(0)

    mock_stepper = MagicMock()
    mock_stepper.sleep_duration = 0
    mock_stepper.ranges.return_value = iter([window])
    connector._stepper = mock_stepper

    async def fake_get_events(start, end):
        connector._stop_event.set()

        raise ValueError("boom")

    connector.get_salesforce_events = AsyncMock(side_effect=fake_get_events)

    await connector.async_run()

    connector.log_exception.assert_called_once()
    _, kwargs = connector.log_exception.call_args
    assert kwargs.get("message") == "Failed to forward events"


class FakeIntake:
    """Records the events pushed to the intake. Can fail on a given push to simulate a crash of the connector."""

    def __init__(self, fail_on_call: int | None = None):
        self.fail_on_call = fail_on_call
        self.calls = 0
        self.batches: list[list[str]] = []

    async def push(self, events: list[str]) -> list[str]:
        self.calls += 1
        if self.fail_on_call is not None and self.calls == self.fail_on_call:
            raise RuntimeError("connector killed")

        self.batches.append(list(events))

        return ["id-{0}".format(index) for index in range(len(events))]

    @property
    def event_ids(self) -> list[str]:
        return [json.loads(event)["EVENT_ID"] for batch in self.batches for event in batch]


def _csv(prefix: str, nb_rows: int) -> str:
    return "\n".join(["EVENT_ID,VALUE"] + ["{0}-{1},value-{1}".format(prefix, index) for index in range(nb_rows)])


def _event_ids(prefix: str, nb_rows: int) -> list[str]:
    return ["{0}-{1}".format(prefix, index) for index in range(nb_rows)]


def _log_file(log_file_id: str, content: str, length: int | None = None) -> EventLogFile:
    created_date = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()

    return EventLogFile(
        Id=log_file_id,
        EventType="API",
        LogFile="/services/data/v58.0/sobjects/EventLogFile/{0}/LogFile".format(log_file_id),
        LogDate=created_date,
        CreatedDate=created_date,
        LogFileLength=length if length is not None else len(content.encode("utf-8")),
    )


@pytest.fixture
def window() -> tuple[datetime, datetime]:
    end = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=15)

    return end - timedelta(minutes=10), end


@pytest.fixture
def connector_factory(client_id, client_secret, salesforce_url, session_faker) -> Callable[..., SalesforceConnector]:
    """Build connectors sharing the same configuration, each one with its own storage."""
    intake_key = session_faker.word()

    def build(data_path: Path, intake: FakeIntake, log_files: list[EventLogFile]) -> SalesforceConnector:
        connector = SalesforceConnector(module=SalesforceModule(), data_path=data_path)
        connector.log = MagicMock()
        connector.log_exception = MagicMock()
        connector.push_data_to_intakes = AsyncMock(side_effect=intake.push)
        # High rate limit: the default one (25 requests per 20 seconds) would slow down tests with many files
        connector.module.configuration = SalesforceModuleConfig(
            client_id=client_id, client_secret=client_secret, base_url=salesforce_url, rate_limit="1000/1"
        )
        connector.configuration = SalesforceConnectorConfig(intake_key=intake_key)
        connector.salesforce_client.get_log_files = AsyncMock(
            return_value=SalesforceEventLogFilesResponse(totalSize=len(log_files), done=True, records=log_files)
        )

        return connector

    return build


def _restart(
    connector: SalesforceConnector,
    tmp_path: Path,
    connector_factory: Callable[..., SalesforceConnector],
    intake: FakeIntake,
    log_files: list[EventLogFile],
) -> SalesforceConnector:
    """Simulate a restart of the pod: a new connector instance loading the context.json persisted on disk."""
    storage = Path(tempfile.mkdtemp(dir=tmp_path))
    shutil.copy(Path(connector._data_path) / "context.json", storage / "context.json")

    return connector_factory(storage, intake, log_files)


def _mock_log_files_content(mocked_responses, salesforce_url: str, http_token, contents: dict[str, str]) -> None:
    token_data = http_token.dict()
    token_data["id"] = token_data["tid"]

    mocked_responses.post(
        urljoin(salesforce_url, "services/oauth2/token?grant_type=client_credentials"),
        status=200,
        payload=token_data,
        repeat=True,
    )

    for log_file_id, content in contents.items():
        mocked_responses.get(
            urljoin(salesforce_url, "services/data/v58.0/sobjects/EventLogFile/{0}/LogFile".format(log_file_id)),
            status=200,
            body=content.encode("utf-8"),
            repeat=True,
        )


@pytest.mark.asyncio
async def test_restart_between_files_does_not_forward_files_again(
    tmp_path, connector_factory, window, salesforce_url, http_token
):
    """A connector killed in the middle of a window does not forward again the files it already forwarded."""
    contents = {"file-{0}".format(index): _csv("file-{0}".format(index), 3) for index in range(3)}
    log_files = [_log_file(log_file_id, content) for log_file_id, content in contents.items()]

    first_intake = FakeIntake(fail_on_call=3)
    first_run = connector_factory(Path(tempfile.mkdtemp(dir=tmp_path)), first_intake, log_files)

    with aioresponses() as mocked_responses:
        _mock_log_files_content(mocked_responses, salesforce_url, http_token, contents)

        # Killed while forwarding the third file
        with pytest.raises(RuntimeError):
            await first_run.get_salesforce_events(*window)

        second_intake = FakeIntake()
        second_run = _restart(first_run, tmp_path, connector_factory, second_intake, log_files)

        result = await second_run.get_salesforce_events(*window)

    assert first_intake.event_ids == _event_ids("file-0", 3) + _event_ids("file-1", 3)
    assert second_intake.event_ids == _event_ids("file-2", 3)
    assert result == 3


@pytest.mark.asyncio
async def test_restart_in_window_larger_than_log_file_cache_does_not_forward_files_again(
    tmp_path, connector_factory, window, salesforce_url, http_token
):
    """Files of the current window stay deduplicated after a restart even when the LRU cache evicted them."""
    nb_files = SalesforceConnector.LOG_FILE_CACHE_SIZE + 50
    contents = {"file-{0:03d}".format(index): _csv("file-{0:03d}".format(index), 1) for index in range(nb_files)}
    log_files = [_log_file(log_file_id, content) for log_file_id, content in contents.items()]

    first_intake = FakeIntake(fail_on_call=121)
    first_run = connector_factory(Path(tempfile.mkdtemp(dir=tmp_path)), first_intake, log_files)

    with aioresponses() as mocked_responses:
        _mock_log_files_content(mocked_responses, salesforce_url, http_token, contents)

        with pytest.raises(RuntimeError):
            await first_run.get_salesforce_events(*window)

        second_intake = FakeIntake()
        second_run = _restart(first_run, tmp_path, connector_factory, second_intake, log_files)

        # The first files of the window are no longer in the LRU cache, but still known as processed
        assert "file-000" not in second_run.log_file_cache
        assert second_run.is_log_file_processed("file-000")

        await second_run.get_salesforce_events(*window)

    all_event_ids = first_intake.event_ids + second_intake.event_ids
    assert len(first_intake.event_ids) == 120
    assert len(second_intake.event_ids) == nb_files - 120
    assert sorted(all_event_ids) == sorted(_event_ids(log_file_id, 1)[0] for log_file_id in contents)

    # Completing the window moves the checkpoint and resets the per-window state in the same write
    second_run.update_stepper(window[1])

    with second_run.context as cache:
        assert cache["last_event_date"] == window[1].isoformat()
        assert cache["window_processed_log_files"] == []
        assert "log_file_progress" not in cache
        assert len(cache["processed_log_files"]) == SalesforceConnector.LOG_FILE_CACHE_SIZE
        assert cache["processed_log_files"][-1] == "file-{0:03d}".format(nb_files - 1)


@pytest.mark.asyncio
async def test_large_log_file_is_forwarded_in_batches(
    tmp_path, monkeypatch, connector_factory, window, salesforce_url, http_token
):
    """Rows are streamed from disk and pushed by batches, whatever the size of the file."""
    monkeypatch.setenv("PUSH_BATCH_SIZE", "10")

    contents = {"big-file": _csv("big-file", 25)}
    log_files = [_log_file("big-file", contents["big-file"], length=1024 * 1024 * 1024)]

    intake = FakeIntake()
    connector = connector_factory(Path(tempfile.mkdtemp(dir=tmp_path)), intake, log_files)
    assert connector.push_batch_size == 10

    with aioresponses() as mocked_responses:
        _mock_log_files_content(mocked_responses, salesforce_url, http_token, contents)

        result = await connector.get_salesforce_events(*window)

    assert result == 25
    assert [len(batch) for batch in intake.batches] == [10, 10, 5]
    assert intake.event_ids == _event_ids("big-file", 25)
    assert connector.is_log_file_processed("big-file")


@pytest.mark.asyncio
async def test_interrupted_log_file_resumes_after_last_forwarded_batch(
    tmp_path, monkeypatch, connector_factory, window, salesforce_url, http_token
):
    """A connector killed in the middle of a file resumes after the last batch accepted by the intake."""
    monkeypatch.setenv("PUSH_BATCH_SIZE", "10")

    contents = {"big-file": _csv("big-file", 25)}
    log_files = [_log_file("big-file", contents["big-file"])]

    first_intake = FakeIntake(fail_on_call=3)
    first_run = connector_factory(Path(tempfile.mkdtemp(dir=tmp_path)), first_intake, log_files)

    with aioresponses() as mocked_responses:
        _mock_log_files_content(mocked_responses, salesforce_url, http_token, contents)

        with pytest.raises(RuntimeError):
            await first_run.get_salesforce_events(*window)

        with first_run.context as cache:
            assert cache["log_file_progress"] == {"big-file": 20}

        second_intake = FakeIntake()
        second_run = _restart(first_run, tmp_path, connector_factory, second_intake, log_files)

        result = await second_run.get_salesforce_events(*window)

    assert first_intake.event_ids == _event_ids("big-file", 25)[:20]
    assert second_intake.event_ids == _event_ids("big-file", 25)[20:]
    assert result == 5

    with second_run.context as cache:
        assert "log_file_progress" not in cache
        assert cache["window_processed_log_files"] == ["big-file"]


@pytest.mark.asyncio
async def test_interrupted_log_file_resumes_when_log_files_come_in_another_order(
    tmp_path, monkeypatch, connector_factory, window, salesforce_url, http_token
):
    """
    Salesforce does not guarantee the order of the log files: forwarding another file first after a restart does not
    reset the progress of the interrupted file.
    """
    monkeypatch.setenv("PUSH_BATCH_SIZE", "10")

    contents = {"big-file": _csv("big-file", 25), "small-file": _csv("small-file", 3)}
    big_file = _log_file("big-file", contents["big-file"])
    small_file = _log_file("small-file", contents["small-file"])

    first_intake = FakeIntake(fail_on_call=3)
    first_run = connector_factory(Path(tempfile.mkdtemp(dir=tmp_path)), first_intake, [big_file, small_file])

    with aioresponses() as mocked_responses:
        _mock_log_files_content(mocked_responses, salesforce_url, http_token, contents)

        with pytest.raises(RuntimeError):
            await first_run.get_salesforce_events(*window)

        second_intake = FakeIntake()
        second_run = _restart(first_run, tmp_path, connector_factory, second_intake, [small_file, big_file])

        result = await second_run.get_salesforce_events(*window)

    assert first_intake.event_ids == _event_ids("big-file", 25)[:20]
    assert second_intake.event_ids == _event_ids("small-file", 3) + _event_ids("big-file", 25)[20:]
    assert result == 8

    with second_run.context as cache:
        assert "log_file_progress" not in cache
        assert cache["window_processed_log_files"] == ["big-file", "small-file"]


@pytest.mark.asyncio
async def test_progress_of_several_interrupted_log_files_is_kept(connector):
    """Each interrupted log file keeps its own offset until it is marked processed."""
    connector.save_log_file_offset("log_1", 10)
    connector.save_log_file_offset("log_2", 20)

    connector.mark_log_file_processed("log_2")

    assert connector.get_log_file_offset("log_1") == 10
    assert connector.get_log_file_offset("log_2") == 0

    with connector.context as cache:
        assert cache["log_file_progress"] == {"log_1": 10}


@pytest.mark.asyncio
async def test_first_window_is_persisted_before_being_processed(tmp_path, connector_factory):
    """A connector restarted before completing its first window resumes it instead of starting a new one."""
    first_run = connector_factory(Path(tempfile.mkdtemp(dir=tmp_path)), FakeIntake(), [])
    first_stepper = first_run.stepper

    with first_run.context as cache:
        assert cache["last_event_date"] == first_stepper.start.isoformat()

    second_run = _restart(first_run, tmp_path, connector_factory, FakeIntake(), [])

    assert second_run.stepper.start == first_stepper.start
    assert second_run.stepper.end == first_stepper.end


@pytest.mark.asyncio
async def test_chunk_size_is_at_least_one_byte(tmp_path, monkeypatch, connector_factory):
    """A chunk size of 0 would end every download at once: it is raised to 1 byte."""
    monkeypatch.setenv("CHUNK_SIZE", "0")

    connector = connector_factory(Path(tempfile.mkdtemp(dir=tmp_path)), FakeIntake(), [])

    assert connector.chunk_size == 1


@pytest.mark.asyncio
async def test_log_file_offset_only_applies_to_its_log_file(connector):
    """The saved offset belongs to one log file and is ignored for the others."""
    assert connector.get_log_file_offset("log_1") == 0

    connector.save_log_file_offset("log_1", 20000)

    assert connector.get_log_file_offset("log_1") == 20000
    assert connector.get_log_file_offset("log_2") == 0

    connector.mark_log_file_processed("log_1")

    assert connector.get_log_file_offset("log_1") == 0


@pytest.mark.asyncio
async def test_temporary_file_is_deleted_when_forwarding_fails(
    tmp_path, monkeypatch, connector_factory, window, salesforce_url, http_token
):
    """The downloaded log file is removed from the disk even if forwarding its events fails."""
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(downloads))

    contents = {"file-0": _csv("file-0", 3)}
    log_files = [_log_file("file-0", contents["file-0"])]

    intake = FakeIntake(fail_on_call=1)
    connector = connector_factory(Path(mkdtemp(dir=tmp_path)), intake, log_files)

    with aioresponses() as mocked_responses:
        _mock_log_files_content(mocked_responses, salesforce_url, http_token, contents)

        with pytest.raises(RuntimeError):
            await connector.get_salesforce_events(*window)

        assert os.listdir(downloads) == []
        assert not connector.is_log_file_processed("file-0")

        # The next attempt succeeds and cleans up too
        await connector.get_salesforce_events(*window)

    assert os.listdir(downloads) == []
    assert intake.event_ids == _event_ids("file-0", 3)


@pytest.mark.asyncio
async def test_log_file_cache_reload_keeps_most_recent_ids(connector):
    """After a reload, the oldest processed log files are evicted first."""
    for log_file_id in ["log_1", "log_2", "log_3"]:
        connector.mark_log_file_processed(log_file_id)

    reloaded_cache = connector._load_log_file_cache(3)
    reloaded_cache["log_4"] = True

    assert list(reloaded_cache.keys()) == ["log_2", "log_3", "log_4"]


@pytest.mark.asyncio
async def test_context_from_previous_version_is_loaded(symphony_storage, connector_factory):
    """A context.json written by a previous version of the connector is still understood."""
    last_event_date = datetime.now(timezone.utc) - timedelta(hours=1)
    with open(os.path.join(symphony_storage, "context.json"), "w") as context_file:
        json.dump(
            {"last_event_date": last_event_date.isoformat(), "processed_log_files": ["log_1", "log_2"]},
            context_file,
        )

    connector = connector_factory(Path(symphony_storage), FakeIntake(), [])

    assert connector.stepper.start == last_event_date
    assert connector.is_log_file_processed("log_1")
    assert connector.is_log_file_processed("log_2")
    assert connector.window_log_files == set()
    assert connector.get_log_file_offset("log_1") == 0


@pytest.mark.asyncio
async def test_backoff_delay_is_exponential_and_capped(connector):
    delays = []
    for consecutive_errors in range(1, 10):
        connector._consecutive_errors = consecutive_errors
        delays.append(connector._backoff_delay())

    assert delays == [5, 10, 20, 40, 80, 160, 300, 300, 300]

    connector._consecutive_errors = 10_000
    assert connector._backoff_delay() == SalesforceConnector.BACKOFF_MAX_SECONDS


@pytest.mark.asyncio
async def test_salesforce_connector_async_run_backs_off_after_errors(connector):
    """
    Errors are followed by an exponential wait instead of an immediate retry, and the wait resets after a success.
    """
    window = _make_window(0)

    mock_stepper = MagicMock()
    mock_stepper.sleep_duration = 0
    mock_stepper.ranges.side_effect = lambda: iter([window])
    connector._stepper = mock_stepper

    attempts = []

    async def fake_get_events(start, end):
        attempts.append((start, end))
        if len(attempts) <= 2:
            raise ValueError("boom")

        connector._stop_event.set()

        return 1

    connector.get_salesforce_events = AsyncMock(side_effect=fake_get_events)
    connector.update_stepper = MagicMock()

    with patch("salesforce.connector.asyncio.sleep", new=AsyncMock()) as mock_sleep:
        await connector.async_run()

    # The same window is retried after each error
    assert attempts == [window, window, window]

    # 5 seconds after the first error, 10 seconds after the second one
    assert sum(call.args[0] for call in mock_sleep.await_args_list) == 15
    assert connector._consecutive_errors == 0
    connector.update_stepper.assert_called_once_with(window[1])


@pytest.mark.asyncio
async def test_salesforce_connector_async_run_backoff_stops_with_connector(connector):
    """The connector does not wait after an error once it has been asked to stop."""
    window = _make_window(0)

    mock_stepper = MagicMock()
    mock_stepper.sleep_duration = 0
    mock_stepper.ranges.side_effect = lambda: iter([window])
    connector._stepper = mock_stepper

    async def fake_get_events(start, end):
        connector._stop_event.set()

        raise ValueError("boom")

    connector.get_salesforce_events = AsyncMock(side_effect=fake_get_events)

    with patch("salesforce.connector.asyncio.sleep", new=AsyncMock()) as mock_sleep:
        await connector.async_run()

    mock_sleep.assert_not_awaited()
    assert connector._consecutive_errors == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("nb_rows,expected_batches", [(20, [10, 10]), (0, [])])
async def test_log_file_without_trailing_batch_is_marked_processed(
    tmp_path, monkeypatch, connector_factory, window, salesforce_url, http_token, nb_rows, expected_batches
):
    """No empty push when the last batch is full or the file has no rows, and the file is still marked processed."""
    monkeypatch.setenv("PUSH_BATCH_SIZE", "10")

    contents = {"file-0": _csv("file-0", nb_rows)}
    log_files = [_log_file("file-0", contents["file-0"])]

    intake = FakeIntake()
    connector = connector_factory(Path(tempfile.mkdtemp(dir=tmp_path)), intake, log_files)

    with aioresponses() as mocked_responses:
        _mock_log_files_content(mocked_responses, salesforce_url, http_token, contents)

        result = await connector.get_salesforce_events(*window)

    assert result == nb_rows
    assert [len(batch) for batch in intake.batches] == expected_batches
    assert connector.is_log_file_processed("file-0")

    with connector.context as cache:
        assert "log_file_progress" not in cache
