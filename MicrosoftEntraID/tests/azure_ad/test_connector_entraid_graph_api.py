from unittest.mock import AsyncMock, Mock, patch

import httpx
import pytest

from microsoft_entra_id_modules.azure_ad import connector_entraid_graph_api
from microsoft_entra_id_modules.azure_ad.connector_entraid_graph_api import MicrosoftEntraIdGraphApiConnector
from microsoft_entra_id_modules.azure_ad.module import AzureADModule


@pytest.fixture
def entraid_connector(
    graph_api_client, symphony_storage, mock_push_data_to_intakes
) -> MicrosoftEntraIdGraphApiConnector:
    module = AzureADModule()
    module.configuration = {
        "tenant_id": "tenant_id",
        "client_id": "client_id",
        "client_secret": "client_secret",
    }
    connector = MicrosoftEntraIdGraphApiConnector(module=module, data_path=symphony_storage)
    connector.configuration = {
        "chunk_size": 1,
        "intake_key": "",
        "frequency": 60,
    }
    connector.push_data_to_intakes = mock_push_data_to_intakes
    connector._client = graph_api_client
    connector._client.close = AsyncMock()
    connector.log_exception = Mock()
    connector.log = Mock()

    return connector


@pytest.fixture
def mock_pages(entraid_connector, signins_page_1, signins_page_2, directory_audits_page_1, directory_audits_page_2):
    audit_logs = entraid_connector._client._client.audit_logs
    audit_logs.sign_ins.get.return_value = signins_page_1
    audit_logs.sign_ins.with_url.return_value.get.return_value = signins_page_2
    audit_logs.directory_audits.get.return_value = directory_audits_page_1
    audit_logs.directory_audits.with_url.return_value.get.return_value = directory_audits_page_2
    return audit_logs


@pytest.fixture
def fake_sleep(entraid_connector):
    """Never wait in tests: sleeping stops the connector loop."""

    async def sleep(_: float) -> None:
        entraid_connector._stop_event.set()

    with patch.object(connector_entraid_graph_api.asyncio, "sleep", side_effect=sleep) as mocked_sleep:
        yield mocked_sleep


def stop_after(connector: MicrosoftEntraIdGraphApiConnector, outcome: int | Exception) -> AsyncMock:
    """single_run mock returning (or raising) the outcome once, then stopping the connector."""

    async def single_run() -> int:
        connector._stop_event.set()
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    return AsyncMock(side_effect=single_run)


@pytest.mark.parametrize("key", ["signin", "directory"])
def test_cache_is_persisted_and_reloaded(entraid_connector, symphony_storage, key):
    cache = entraid_connector.signin_cache if key == "signin" else entraid_connector.directory_alerts_cache
    cache["event-1"] = True
    cache["event-2"] = True
    entraid_connector.persist_cache(key)

    reloaded = MicrosoftEntraIdGraphApiConnector(module=entraid_connector.module, data_path=symphony_storage)

    assert list(reloaded.load_cache(key, maxsize=500).keys()) == ["event-1", "event-2"]


def test_client_is_built_once_from_the_module_configuration(entraid_connector):
    entraid_connector._client = None

    with patch.object(connector_entraid_graph_api, "GraphApi") as graph_api_class:
        assert entraid_connector.client is graph_api_class.return_value
        assert entraid_connector.client is graph_api_class.return_value

    graph_api_class.assert_called_once_with(
        tenant_id="tenant_id", client_id="client_id", client_secret="client_secret"
    )


def test_stop_sets_the_stop_event(entraid_connector):
    entraid_connector._stop_event.clear()

    entraid_connector.stop()

    assert entraid_connector.running is False


@pytest.mark.parametrize(
    "chunk_size, cached_signins, cached_directory_audits, expected_events",
    [
        (1, [], [], 6),
        (3, ["1"], ["3"], 4),
        (1000, ["0", "1", "2"], ["3", "4", "5"], 0),
    ],
)
@pytest.mark.asyncio
async def test_single_run(
    entraid_connector, mock_pages, chunk_size, cached_signins, cached_directory_audits, expected_events
):
    entraid_connector.configuration.chunk_size = chunk_size
    for event_id in cached_signins:
        entraid_connector.signin_cache[event_id] = True
    for event_id in cached_directory_audits:
        entraid_connector.directory_alerts_cache[event_id] = True

    assert await entraid_connector.single_run() == expected_events
    assert set(entraid_connector.signin_cache.keys()) == {"0", "1", "2"}
    assert set(entraid_connector.directory_alerts_cache.keys()) == {"3", "4", "5"}


@pytest.mark.parametrize("run_method", ["run_signin", "run_directory"])
@pytest.mark.asyncio
async def test_runs_stop_iterating_when_the_connector_is_stopped(entraid_connector, mock_pages, run_method):
    entraid_connector._stop_event.set()

    assert await getattr(entraid_connector, run_method)() == 0
    entraid_connector.push_data_to_intakes.assert_not_called()


@pytest.mark.parametrize(
    "pushed_events, log_message, sleeps",
    [
        (3, "Pushed 3 records", False),
        (0, "No records to forward", True),
    ],
)
@pytest.mark.asyncio
async def test_async_run_forwards_events(entraid_connector, fake_sleep, pushed_events, log_message, sleeps):
    entraid_connector._stop_event.clear()
    entraid_connector.single_run = stop_after(entraid_connector, pushed_events)
    client = entraid_connector._client
    entraid_connector._session = Mock(close=AsyncMock())

    await entraid_connector.async_run()

    entraid_connector.log.assert_called_once_with(message=log_message, level="info")
    entraid_connector.log_exception.assert_not_called()
    assert fake_sleep.called is sleeps
    client.close.assert_awaited_once()
    entraid_connector._session.close.assert_awaited_once()


TRANSIENT_ERRORS = [
    pytest.param(httpx.PoolTimeout("pool timeout"), id="pool-timeout"),
    pytest.param(httpx.ReadTimeout("read timeout"), id="read-timeout"),
    pytest.param(TimeoutError("timeout"), id="timeout"),
    pytest.param(httpx.ConnectError("connection refused"), id="connect-error"),
    pytest.param(httpx.ReadError("connection reset"), id="read-error"),
    pytest.param(
        httpx.RemoteProtocolError("<ConnectionTerminated error_code:0, last_stream_id:2147483647>"),
        id="http2-connection-terminated",
    ),
]


@pytest.mark.parametrize("error", TRANSIENT_ERRORS)
@pytest.mark.parametrize("reset_error", [None, RuntimeError("close failed")])
@pytest.mark.asyncio
async def test_async_run_resets_the_client_on_transient_errors(entraid_connector, fake_sleep, error, reset_error):
    entraid_connector._stop_event.clear()
    entraid_connector.single_run = AsyncMock(side_effect=error)
    client = entraid_connector._client
    client.close.side_effect = reset_error

    await entraid_connector.async_run()

    entraid_connector.log_exception.assert_not_called()
    messages = [call.kwargs["message"] for call in entraid_connector.log.call_args_list]
    assert f"({type(error).__name__}: {error}), 1 in a row" in messages[0]
    assert entraid_connector.log.call_args_list[0].kwargs["level"] == "warning"
    assert messages[1:] == (["Failed to reset Graph client cleanly: close failed"] if reset_error else [])
    client.close.assert_awaited_once()
    assert entraid_connector._client is None
    fake_sleep.assert_awaited_once_with(60)


@pytest.fixture
def no_sleep():
    with patch.object(connector_entraid_graph_api.asyncio, "sleep", AsyncMock()) as mocked_sleep:
        yield mocked_sleep


def run_outcomes(connector: MicrosoftEntraIdGraphApiConnector, outcomes: list[int | Exception]) -> None:
    """single_run returns (or raises) the outcomes in turn, and stops the connector after the last one."""
    outcomes = list(outcomes)

    async def single_run() -> int:
        outcome = outcomes.pop(0)
        if not outcomes:
            connector._stop_event.set()
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    connector.single_run = single_run


@pytest.mark.parametrize(
    "outcomes, expected_levels",
    [
        pytest.param([httpx.ConnectError("")] * 3, ["warning", "warning", "error"], id="third-in-a-row"),
        pytest.param([httpx.ConnectError("")] * 4, ["warning", "warning", "error", "error"], id="fourth-in-a-row"),
        pytest.param(
            [httpx.ReadError(""), httpx.ReadError(""), 1, httpx.ReadError(""), httpx.ReadError("")],
            ["warning", "warning", "info", "warning", "warning"],
            id="reset-by-a-successful-poll",
        ),
        pytest.param(
            [httpx.ReadError(""), httpx.ReadError(""), RuntimeError("other"), httpx.ReadError("")],
            ["warning", "warning", "warning"],
            id="reset-by-another-error",
        ),
    ],
)
@pytest.mark.asyncio
async def test_async_run_escalates_consecutive_transient_errors(
    entraid_connector, no_sleep, outcomes, expected_levels
):
    entraid_connector._stop_event.clear()
    entraid_connector._reset_graph_client = AsyncMock()
    run_outcomes(entraid_connector, outcomes)

    await entraid_connector.async_run()

    assert [call.kwargs["level"] for call in entraid_connector.log.call_args_list] == expected_levels
    assert entraid_connector._reset_graph_client.await_count == expected_levels.count(
        "warning"
    ) + expected_levels.count("error")


@pytest.mark.parametrize(
    "error, resets_client, reset_error",
    [
        (RuntimeError("HTTP transport has already been closed"), True, None),
        (RuntimeError("HTTP transport has already been closed"), True, RuntimeError("cleanup failed")),
        (RuntimeError("Broken Transport"), True, None),
        (ValueError("unexpected payload"), False, None),
    ],
)
@pytest.mark.asyncio
async def test_async_run_logs_unexpected_errors(entraid_connector, fake_sleep, error, resets_client, reset_error):
    entraid_connector._stop_event.clear()
    entraid_connector.single_run = AsyncMock(side_effect=error)
    client = entraid_connector._client
    client.close.side_effect = reset_error

    await entraid_connector.async_run()

    entraid_connector.log_exception.assert_called_once_with(
        error, message=f"An exception occurred ({type(error).__name__})"
    )
    messages = [call.kwargs["message"] for call in entraid_connector.log.call_args_list]
    expected_messages = ["Looks like http transport closed, resetting client...."] if resets_client else []
    if resets_client and reset_error:
        expected_messages.append("Failed to reset Graph client cleanly: cleanup failed")
    assert messages == expected_messages
    assert (entraid_connector._client is None) is resets_client
    # Closed once by the reset, or once at the end of async_run
    client.close.assert_awaited_once()
    fake_sleep.assert_awaited_once_with(60)


def test_run_creates_an_event_loop(entraid_connector, without_event_loop):
    """No event loop is running when the SDK calls run() (Python 3.14 no longer creates one implicitly)."""
    entraid_connector.async_run = AsyncMock()

    entraid_connector.run()

    entraid_connector.async_run.assert_awaited_once_with()


@pytest.mark.parametrize("has_client", [True, False])
@pytest.mark.asyncio
async def test_reset_graph_client(entraid_connector, has_client):
    client = entraid_connector._client
    if not has_client:
        entraid_connector._client = None

    await entraid_connector._reset_graph_client()

    assert client.close.await_count == int(has_client)
    assert entraid_connector._client is None
