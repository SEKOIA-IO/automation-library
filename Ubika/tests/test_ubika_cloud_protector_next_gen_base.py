import json
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import httpx
import meteorjson
import pytest
import requests_mock as rm
from cachetools import LRUCache
from respx import MockRouter
from sekoia_automation.constants import EVENT_BYTES_MAX_SIZE
from tenacity import Retrying, stop_after_attempt

from ubika_modules import UbikaModule
from ubika_modules.client import UbikaCloudProtectorNextGenApiClient
from ubika_modules.connector_ubika_cloud_protector_traffic import UbikaCloudProtectorTrafficConnector
from ubika_modules.connector_ubika_cloud_protector_next_gen_alerts import (
    UbikaCloudProtectorNextGenAlertsConnector,
)
from ubika_modules.connector_ubika_cloud_protector_next_gen_base import (
    AuthorizationError,
    AuthorizationTimeoutError,
    FetchEventsException,
    IncompletePushError,
    UbikaCloudProtectorNextGenBaseConnector,
    UbikaCloudProtectorNextGenBaseConnectorConfiguration,
)
from ubika_modules.connector_ubika_cloud_protector_next_gen_traffic_logs import (
    UbikaCloudProtectorNextGenTrafficLogsConnector,
)
from ubika_modules.metrics import EVENTS_LAG, OUTCOMING_EVENTS

from .conftest import acknowledge_all

BASE_MODULE = "ubika_modules.connector_ubika_cloud_protector_next_gen_base"


@pytest.fixture
def trigger(data_storage):
    module = UbikaModule()
    trigger = UbikaCloudProtectorNextGenBaseConnector(module=module, data_path=data_storage)
    trigger.log = MagicMock()
    trigger.log_exception = MagicMock()
    trigger.push_events_to_intakes = MagicMock(side_effect=acknowledge_all)
    trigger._stop_event.wait = MagicMock()
    trigger.configuration = UbikaCloudProtectorNextGenBaseConnectorConfiguration(
        base_url="https://api.ubika.io/",
        namespace="sekoia",
        refresh_token="some_token_here",
        intake_key="intake_key",
        chunk_size=100,
        frequency=60,
        timedelta=5,
        start_time=1,
    )
    # Make client.get a MagicMock so we can stub pagination calls
    trigger._client = MagicMock()
    yield trigger


def test_handle_response_error(trigger):
    request = httpx.Request("GET", "https://sekoia.io")
    # Handle response error with text
    response = httpx.Response(status_code=500, request=request, text="Internal Error")
    with pytest.raises(FetchEventsException) as m:
        trigger._handle_response_error(response)
    assert "Internal Error" in str(m.value)
    assert "500" in str(m.value)
    # Handle response error with JSON
    response = httpx.Response(status_code=500, request=request, json={"error": "Internal Error"})
    with pytest.raises(FetchEventsException) as m:
        trigger._handle_response_error(response)
    assert "Internal Error" in str(m.value)
    # Should not raise
    response = httpx.Response(status_code=200, request=request, json={"spec": {"items": [], "nextPageToken": None}})
    trigger._handle_response_error(response)


def test_get_pages_stops_when_token_missing(trigger):
    """
    If the API returns a page with items but no nextPageToken,
    _get_pages should yield exactly that one page and then stop.
    """
    # First (and only) page: 2 dummy items, nextPageToken=None
    page = {"spec": {"items": [{"x": 1}], "nextPageToken": None}}
    trigger.client.get.return_value = httpx.Response(200, json=page)

    pages = list(trigger._get_pages(endpoint="foo", params={"filters.fromDate": 0}))
    assert pages == [[{"x": 1}]]
    # Only a single HTTP call (no second page)
    assert trigger.client.get.call_count == 1


@pytest.mark.parametrize("exc_cls", [AuthorizationError, AuthorizationTimeoutError])
def test_get_pages_raises_on_next_page_auth_errors(trigger, exc_cls):
    """
    If the second fetch (pagination) raises AuthorizationError or Timeout,
    _get_pages must bubble it up.
    """
    # First call returns a valid page with a token
    first = {"spec": {"items": [{"x": 1}], "nextPageToken": "T1"}}
    trigger.client.get.side_effect = [
        httpx.Response(200, json=first),
        exc_cls("auth failed"),
    ]

    with pytest.raises(exc_cls):
        list(trigger._get_pages(endpoint="foo", params={"filters.fromDate": 0}))

    # 2 calls: initial + follow-up
    assert trigger.client.get.call_count == 2


def test_filter_processed_events_skips_dedup_when_event_id_is_none(trigger):
    trigger.events_cache.clear()
    trigger.get_event_id = MagicMock(side_effect=[None, None])

    events = [{"bad": 1}, {"bad": 1}]
    filtered = trigger.filter_processed_events(events)

    assert filtered == events
    assert len(trigger.events_cache) == 0


def test_filter_processed_events_deduplicates_when_event_id_exists(trigger):
    trigger.events_cache.clear()
    trigger.get_event_id = MagicMock(side_effect=["evt-1", "evt-1"])

    events = [{"a": 1}, {"a": 1}]
    filtered = trigger.filter_processed_events(events)

    assert filtered == [events[0]]
    # The id only enters the cache once the intake acknowledged the event
    assert "evt-1" not in trigger.events_cache


def test_split_events_at_window_end_keeps_the_events_of_the_window(trigger):
    events = [{"timestamp": "999"}, {"timestamp": 1000}, {"timestamp": "1001"}]

    events_in_window, reached_window_end = trigger.split_events_at_window_end(events, end_timestamp=1000)

    # The end of the window is inclusive, the cache deduplicates the events on the boundary
    assert events_in_window == events[:2]
    assert reached_window_end is True


def test_split_events_at_window_end_keeps_events_without_valid_timestamp(trigger):
    events = [{"no_timestamp": 1}, {"timestamp": None}, {"timestamp": "not-a-number"}, {"timestamp": "500"}]

    events_in_window, reached_window_end = trigger.split_events_at_window_end(events, end_timestamp=1000)

    assert events_in_window == events
    assert reached_window_end is False


def test_split_events_at_window_end_warns_about_events_without_valid_timestamp(trigger):
    events = [{"timestamp": float("inf")}, {"timestamp": "not-a-number"}, {"timestamp": "500"}]

    events_in_window, reached_window_end = trigger.split_events_at_window_end(events, end_timestamp=1000)

    assert events_in_window == events
    assert reached_window_end is False
    trigger.log.assert_called_once()
    assert trigger.log.call_args.kwargs["level"] == "warning"
    assert trigger.log.call_args.kwargs["message"].startswith("2 events without a valid timestamp")


def test_split_events_at_window_end_does_not_warn_when_all_timestamps_are_valid(trigger):
    trigger.split_events_at_window_end([{"timestamp": "500"}, {"timestamp": "1500"}], end_timestamp=1000)

    trigger.log.assert_not_called()


def make_alert(uid: str, timestamp_ms: int) -> dict:
    return {"logAlertUid": uid, "timestamp": str(timestamp_ms)}


def make_traffic_log(uid: str, timestamp_ms: int) -> dict:
    return {"request": {"uid": uid}, "timestamp": str(timestamp_ms)}


@pytest.fixture(
    params=[
        (UbikaCloudProtectorNextGenAlertsConnector, make_alert),
        (UbikaCloudProtectorNextGenTrafficLogsConnector, make_traffic_log),
    ],
    ids=["alerts", "traffic_logs"],
)
def next_gen_connector(request, data_storage):
    connector_class, make_event = request.param
    connector = connector_class(module=UbikaModule(), data_path=data_storage)
    connector.log = MagicMock()
    connector.log_exception = MagicMock()
    connector.push_events_to_intakes = MagicMock(side_effect=acknowledge_all)
    connector._stop_event.wait = MagicMock()
    connector.configuration = UbikaCloudProtectorNextGenBaseConnectorConfiguration(
        base_url="https://api.ubika.io/",
        namespace="sekoia",
        refresh_token="some_token_here",
        intake_key="intake_key",
        frequency=60,
        chunk_size=100,
        timedelta=5,
        start_time=1,
    )
    yield connector, make_event


def page(items: list[dict], next_page_token: str | None) -> dict:
    return {"spec": {"items": items, "nextPageToken": next_page_token}}


def pushed_event_ids(connector) -> list[str | None]:
    return [
        connector.get_event_id(meteorjson.loads(event))
        for push in connector.push_events_to_intakes.call_args_list
        for event in push.kwargs["events"]
    ]


@pytest.mark.respx(base_url="https://login.ubika.io", assert_all_called=False)
def test_next_batch_stops_at_the_end_of_the_window(respx_mock: MockRouter, next_gen_connector):
    """
    The next pages are requested with the page token alone, so the API returns events
    past filters.toDate: the batch must not forward them and must stop paginating.
    Otherwise every batch replays everything from its window up to now.
    """
    connector, make_event = next_gen_connector
    respx_mock.post("/auth/realms/main/protocol/openid-connect/token").mock(
        return_value=httpx.Response(
            200, json={"access_token": "foo-token", "token_type": "bearer", "expires_in": 1799}
        )
    )

    start = datetime.fromtimestamp(1747326560, tz=timezone.utc)
    end = datetime.fromtimestamp(1747326620, tz=timezone.utc)
    start_ms = int(start.timestamp() * 1000)
    end_ms = int(end.timestamp() * 1000)
    url = f"{connector.configuration.base_url}rest/logs.ubika.io/v1/ns/sekoia/{connector.endpoint}"

    respx_mock.get(
        url,
        params={
            "filters.fromDate": str(start_ms),
            "filters.toDate": str(end_ms),
            "pagination.realtime": True,
            "pagination.pageSize": 100,
        },
    ).mock(return_value=httpx.Response(200, json=page([make_event("event-1", start_ms + 1)], "token1")))
    respx_mock.get(
        url,
        params={"pagination.pageToken": "token1", "pagination.pageSize": 100, "pagination.realtime": True},
    ).mock(
        return_value=httpx.Response(
            200, json=page([make_event("event-2", end_ms), make_event("event-3", end_ms + 1)], "token2")
        )
    )
    page_past_the_window = respx_mock.get(
        url,
        params={"pagination.pageToken": "token2", "pagination.pageSize": 100, "pagination.realtime": True},
    ).mock(return_value=httpx.Response(200, json=page([make_event("event-4", end_ms + 3_600_000)], "token3")))

    connector.next_batch(start, end)

    assert pushed_event_ids(connector) == ["event-1", "event-2"]
    assert page_past_the_window.call_count == 0
    # The events past the window must stay out of the cache: the next windows will collect them
    assert "event-3" not in connector.events_cache
    with connector.context as cache:
        assert cache["most_recent_date_seen"] == end.isoformat()


def test_next_batch_events_past_the_window_are_collected_by_the_next_window(next_gen_connector):
    connector, make_event = next_gen_connector
    start = datetime.fromtimestamp(1747326560, tz=timezone.utc)
    end = datetime.fromtimestamp(1747326620, tz=timezone.utc)
    next_end = datetime.fromtimestamp(1747326680, tz=timezone.utc)
    end_ms = int(end.timestamp() * 1000)

    connector._get_pages = MagicMock(
        side_effect=[
            iter([[make_event("event-1", end_ms - 1), make_event("event-2", end_ms + 1)]]),
            iter([[make_event("event-2", end_ms + 1)]]),
        ]
    )

    connector.next_batch(start, end)
    assert pushed_event_ids(connector) == ["event-1"]

    connector.next_batch(end, next_end)
    assert pushed_event_ids(connector) == ["event-1", "event-2"]


def test_configurations_from_dict_apply_defaults(data_storage):
    # The platform hands the configurations over as dictionaries, without the optional keys
    module = UbikaModule()
    module.configuration = {}

    next_gen = UbikaCloudProtectorNextGenBaseConnector(module=module, data_path=data_storage)
    next_gen.configuration = {"intake_key": "intake_key", "namespace": "sekoia", "refresh_token": "token"}
    assert next_gen.configuration.base_url == "https://api.ubika.io/"
    assert next_gen.configuration.frequency == 60
    assert next_gen.configuration.chunk_size == 1000
    assert next_gen.configuration.timedelta == 5
    assert next_gen.configuration.start_time == 1

    legacy = UbikaCloudProtectorTrafficConnector(module=module, data_path=data_storage)
    legacy.configuration = {"intake_key": "intake_key", "provider": "provider", "tenant": "tenant", "token": "token"}
    assert legacy.configuration.frequency == 60
    assert legacy.configuration.chunk_size == 1000


WINDOW_START = datetime.fromtimestamp(1747326560, tz=timezone.utc)
WINDOW_END = datetime.fromtimestamp(1747326620, tz=timezone.utc)
IN_WINDOW_MS = int(WINDOW_START.timestamp() * 1000) + 1


def checkpoint(connector) -> str | None:
    with connector.context as cache:
        return cache.get("most_recent_date_seen")


def persisted_cache(connector) -> list[str]:
    with connector.cache_context as cache:
        return cache.get("events_cache", [])


def logged_messages(connector) -> list[str]:
    return [call.kwargs["message"] for call in connector.log.call_args_list]


def outcoming_events(connector) -> float:
    return OUTCOMING_EVENTS.labels(intake_key=connector.configuration.intake_key)._value.get()


@pytest.mark.parametrize("acknowledged", [[], ["intake-id-0"]], ids=["failed", "partial"])
def test_next_batch_incomplete_push_keeps_the_window(next_gen_connector, acknowledged):
    connector, make_event = next_gen_connector
    connector._get_pages = MagicMock(
        return_value=[[make_event("event-1", IN_WINDOW_MS), make_event("event-2", IN_WINDOW_MS)]]
    )
    connector.push_events_to_intakes = MagicMock(return_value=acknowledged)
    forwarded_before = outcoming_events(connector)

    with pytest.raises(IncompletePushError, match=f"acknowledged {len(acknowledged)} of 2 events"):
        connector.next_batch(WINDOW_START, WINDOW_END)

    assert checkpoint(connector) == WINDOW_START.isoformat()
    assert len(connector.events_cache) == 0
    assert outcoming_events(connector) - forwarded_before == len(acknowledged)
    assert not any(message.startswith("Forwarded") for message in logged_messages(connector))


def test_run_retries_the_window_after_an_incomplete_push(monkeypatch, next_gen_connector):
    """
    The SDK calls run() again when it returns: the same window must be fetched again,
    without sending again the pages that were already acknowledged.
    """
    connector, make_event = next_gen_connector
    with connector.context as cache:
        cache["most_recent_date_seen"] = datetime.now(timezone.utc).isoformat()
    initial_checkpoint = checkpoint(connector)
    event_ms = int(connector.stepper.start.timestamp() * 1000)
    windows = []
    # The stepper sleeps after a successful window, as the next one is in the future: stop there
    monkeypatch.setattr(time, "sleep", lambda _: connector._stop_event.set())

    def get_pages(endpoint, params):
        windows.append((params["filters.fromDate"], params["filters.toDate"]))
        yield [make_event("event-1", event_ms)]
        yield [make_event("event-2", event_ms), make_event("event-3", event_ms)]

    connector._get_pages = get_pages
    connector.push_events_to_intakes = MagicMock(side_effect=[["id-1"], ["id-2"]])

    connector.run()

    connector.log_exception.assert_called_once()
    assert isinstance(connector.log_exception.call_args.args[0], IncompletePushError)
    assert connector.log_exception.call_args.kwargs["message"] == "Failed to forward events to the intake"
    assert checkpoint(connector) == initial_checkpoint
    # run() saves the cache when it stops: only the acknowledged page must be there
    assert persisted_cache(connector) == ["event-1"]

    connector.push_events_to_intakes = MagicMock(side_effect=acknowledge_all)
    window_end = connector.stepper.end

    connector.run()

    assert len(windows) == 2
    assert windows[0] == windows[1]
    assert pushed_event_ids(connector) == ["event-2", "event-3"]
    assert checkpoint(connector) == window_end.isoformat()
    assert persisted_cache(connector) == ["event-1", "event-2", "event-3"]


def test_next_batch_deduplicates_events_within_a_page(next_gen_connector):
    connector, make_event = next_gen_connector
    connector._get_pages = MagicMock(
        return_value=[[make_event("event-1", IN_WINDOW_MS), make_event("event-1", IN_WINDOW_MS)]]
    )

    connector.next_batch(WINDOW_START, WINDOW_END)

    assert pushed_event_ids(connector) == ["event-1"]
    assert list(connector.events_cache) == ["event-1"]
    assert "Forwarded 1 events to the intake" in logged_messages(connector)


@pytest.fixture
def intake(next_gen_connector):
    """
    Use the real SDK push, with a mocked intake and without its retries (up to one hour)
    """
    connector, _ = next_gen_connector
    del connector.push_events_to_intakes
    connector.configuration.intake_server = "https://intake.test"
    connector._retry = lambda: Retrying(stop=stop_after_attempt(1), reraise=True)

    with rm.Mocker() as mocker:
        yield mocker
    connector._executor.shutdown(wait=True)


def acknowledge_request(request, context) -> dict:
    return {"event_ids": acknowledge_all(request.json()["jsons"])}


def test_next_batch_with_sdk_push_retries_after_intake_error(next_gen_connector, intake):
    connector, make_event = next_gen_connector
    connector._get_pages = MagicMock(return_value=[[make_event("event-1", IN_WINDOW_MS)]])
    route = intake.post(
        "https://intake.test/batch", [{"status_code": 503}, {"status_code": 200, "json": acknowledge_request}]
    )

    with pytest.raises(IncompletePushError):
        connector.next_batch(WINDOW_START, WINDOW_END)
    assert checkpoint(connector) == WINDOW_START.isoformat()

    connector.next_batch(WINDOW_START, WINDOW_END)

    assert route.call_count == 2
    sent = [connector.get_event_id(meteorjson.loads(event)) for event in route.last_request.json()["jsons"]]
    assert sent == ["event-1"]
    assert checkpoint(connector) == WINDOW_END.isoformat()


def test_next_batch_with_sdk_push_oversized_event_does_not_block_the_window(next_gen_connector, intake):
    connector, make_event = next_gen_connector

    def make_event_of_length(uid: str, length: int) -> dict:
        event = {**make_event(uid, IN_WINDOW_MS), "padding": ""}
        event["padding"] = "x" * (length - len(meteorjson.dumps(event)))
        return event

    # Fewer characters than the limit, but more bytes: the SDK would push it, and the intake refuse it
    multi_byte_event = {**make_event("too-many-bytes", IN_WINDOW_MS), "padding": "é" * (EVENT_BYTES_MAX_SIZE // 2)}

    connector._get_pages = MagicMock(
        return_value=[
            [
                make_event_of_length("longest-accepted", EVENT_BYTES_MAX_SIZE),
                make_event_of_length("too-long", EVENT_BYTES_MAX_SIZE + 1),
            ],
            [multi_byte_event],
        ]
    )
    route = intake.post("https://intake.test/batch", json=acknowledge_request)

    connector.next_batch(WINDOW_START, WINDOW_END)

    assert route.call_count == 1
    sent = [connector.get_event_id(meteorjson.loads(event)) for event in route.last_request.json()["jsons"]]
    assert sent == ["longest-accepted"]
    assert checkpoint(connector) == WINDOW_END.isoformat()
    warnings = [call.kwargs["message"] for call in connector.log.call_args_list if call.kwargs["level"] == "warning"]
    assert warnings == [f"Discarded 1 events longer than {EVENT_BYTES_MAX_SIZE} bytes"] * 2


def run_windows(connector, *outcomes) -> None:
    """
    Call run() once per outcome of next_batch (an exception, or None for a success), like the SDK does
    """
    for outcome in outcomes:
        connector.stepper = MagicMock(ranges=MagicMock(return_value=[(WINDOW_START, WINDOW_END)]))
        connector.next_batch = MagicMock(side_effect=[outcome])
        connector.run()


def backoff_delays(connector) -> list[int]:
    return [call.args[0] for call in connector._stop_event.wait.call_args_list]


def blocked_logs(connector) -> list[dict]:
    return [call.kwargs for call in connector.log.call_args_list if "keeps refusing" in call.kwargs["message"]]


def test_run_backoff_grows_is_capped_and_resets(next_gen_connector):
    connector, _ = next_gen_connector

    # Any failure counts, not only the incomplete pushes
    run_windows(connector, *[IncompletePushError("refused"), FetchEventsException("error")] * 4)
    assert backoff_delays(connector) == [2, 4, 8, 16, 32, 60, 60, 60]

    connector._stop_event.wait.reset_mock()
    run_windows(connector, None)
    assert backoff_delays(connector) == []

    run_windows(connector, FetchEventsException("error"))
    assert backoff_delays(connector) == [2]


def test_run_releases_the_client_before_the_backoff(next_gen_connector):
    connector, _ = next_gen_connector
    client = connector._client = MagicMock()
    connector.events_cache["event-1"] = True

    def check_state(_):
        client.close.assert_called_once()
        assert persisted_cache(connector) == ["event-1"]

    connector._stop_event.wait.side_effect = check_state

    run_windows(connector, IncompletePushError("refused"))

    connector._stop_event.wait.assert_called_once()


def test_run_backoff_ends_early_on_stop(next_gen_connector):
    connector, _ = next_gen_connector
    del connector._stop_event.wait  # use the real wait
    connector._consecutive_failures = 10

    def stop_and_fail(start, end):
        connector._stop_event.set()
        raise FetchEventsException("error")

    connector.stepper = MagicMock(ranges=MagicMock(return_value=[(WINDOW_START, WINDOW_END)]))
    connector.next_batch = stop_and_fail
    started = time.monotonic()

    connector.run()

    assert connector._consecutive_failures == 11
    assert time.monotonic() - started < 5


def test_run_reports_a_blocked_window_once(next_gen_connector):
    connector, _ = next_gen_connector
    refused = IncompletePushError("refused")

    run_windows(connector, *[refused] * 4)
    assert blocked_logs(connector) == []

    run_windows(connector, *[refused] * 4)
    assert len(blocked_logs(connector)) == 1
    # A critical log would stop the connector, although its configuration is right
    assert blocked_logs(connector)[0]["level"] == "error"
    assert WINDOW_END.isoformat() in blocked_logs(connector)[0]["message"]

    # A success resets the counter
    run_windows(connector, None, *[refused] * 4)
    assert len(blocked_logs(connector)) == 1
    run_windows(connector, refused)
    assert len(blocked_logs(connector)) == 2


@pytest.mark.parametrize(
    "response, expected_level",
    [
        # Refused refresh token: the user must change the configuration
        (httpx.Response(400, json={"error": "invalid_grant", "error_description": "Token is not active"}), "critical"),
        (httpx.Response(400, json={"error": "invalid_request", "error_description": "No refresh token"}), "critical"),
        # Failures on the side of Ubika or of the network
        (httpx.Response(500, json={"error": "invalid_grant", "error_description": "oops"}), "error"),
        (httpx.Response(503, json={"error": "unavailable", "error_description": "maintenance"}), "error"),
        (httpx.Response(502, text="<html>Bad gateway</html>"), "error"),
        (httpx.Response(429, json=["unexpected"]), "error"),
        (httpx.Response(401, json={"error": "invalid_client"}), "error"),
        (httpx.Response(403, json={"error": {"code": 403}}), "error"),
        (httpx.ConnectError("unreachable"), "error"),
        (httpx.ReadTimeout("timeout"), "error"),
    ],
)
def test_authorization_failure_is_critical_only_for_a_refused_token(trigger, monkeypatch, response, expected_level):
    monkeypatch.setattr("time.sleep", MagicMock())
    # The real client, to go through the authentication
    trigger._client = UbikaCloudProtectorNextGenApiClient(refresh_token="token")

    with MockRouter(assert_all_called=False) as router:
        route = router.post("https://login.ubika.io/auth/realms/main/protocol/openid-connect/token")
        if isinstance(response, Exception):
            route.mock(side_effect=response)
        else:
            route.mock(return_value=response)

        with pytest.raises((AuthorizationError, AuthorizationTimeoutError)):
            list(trigger._get_pages("security-events", {}))

    assert [call.kwargs["level"] for call in trigger.log.call_args_list] == [expected_level]


def test_run_updates_the_lag_on_failure(next_gen_connector):
    connector, _ = next_gen_connector
    lag = EVENTS_LAG.labels(intake_key=connector.configuration.intake_key)
    lag.set(0)

    run_windows(connector, IncompletePushError("refused"))

    expected = datetime.now(timezone.utc) - timedelta(minutes=5) - WINDOW_END
    assert lag._value.get() == pytest.approx(expected.total_seconds(), abs=5)


def test_next_batch_stopped_between_pages_keeps_the_checkpoint(next_gen_connector):
    connector, make_event = next_gen_connector
    connector._client = MagicMock()
    connector._client.get.side_effect = [
        httpx.Response(200, json=page([make_event("event-1", IN_WINDOW_MS)], "token1")),
        httpx.Response(200, json=page([make_event("event-2", IN_WINDOW_MS)], None)),
    ]

    def acknowledge_and_stop(events):
        connector._stop_event.set()
        return acknowledge_all(events)

    connector.push_events_to_intakes = MagicMock(side_effect=acknowledge_and_stop)

    connector.next_batch(WINDOW_START, WINDOW_END)

    assert pushed_event_ids(connector) == ["event-1"]
    assert checkpoint(connector) == WINDOW_START.isoformat()
    # The forwarded page is not sent again at the next start
    assert persisted_cache(connector) == ["event-1"]


def test_retry_does_not_resend_acknowledged_events_of_a_window_larger_than_the_cache(next_gen_connector):
    connector, make_event = next_gen_connector
    connector.events_cache = LRUCache(maxsize=2)
    first_page = [make_event(f"event-{i}", IN_WINDOW_MS) for i in range(5)]
    last_page = [make_event("event-last", IN_WINDOW_MS)]
    connector._get_pages = MagicMock(return_value=[first_page, last_page])
    connector.push_events_to_intakes = MagicMock(side_effect=[acknowledge_all(first_page), []])

    with pytest.raises(IncompletePushError):
        connector.next_batch(WINDOW_START, WINDOW_END)

    connector.push_events_to_intakes = MagicMock(side_effect=acknowledge_all)
    connector.next_batch(WINDOW_START, WINDOW_END)

    assert pushed_event_ids(connector) == ["event-last"]

    # The ids are released by the next window
    connector._get_pages = MagicMock(return_value=[])
    connector.next_batch(WINDOW_END, WINDOW_END + timedelta(minutes=1))
    assert connector._window_event_ids == set()


@pytest.mark.parametrize("failing_log", ["Fetched and forwarded events", "Current lag"])
def test_completed_window_is_not_sent_again_when_a_later_log_fails(next_gen_connector, failing_log):
    connector, make_event = next_gen_connector
    connector.events_cache = LRUCache(maxsize=2)
    event_ms = int(connector.stepper.start.timestamp() * 1000)
    connector._get_pages = MagicMock(return_value=[[make_event(f"event-{i}", event_ms) for i in range(5)]])

    def log(message, level):
        if message.startswith(failing_log):
            # The SDK raises when it cannot send its logs
            raise RuntimeError("logs API unavailable")

    connector.log = log
    for _ in range(2):
        try:
            connector.run()
        except RuntimeError:
            pass

    assert connector._get_pages.call_count == 2
    assert connector.push_events_to_intakes.call_count == 1


@pytest.mark.parametrize("value", ["\ud800", 2**70], ids=["lone surrogate", "huge integer"])
def test_next_batch_forwards_events_that_meteorjson_refuses(next_gen_connector, intake, value):
    connector, make_event = next_gen_connector
    event = {**make_event("event-1", IN_WINDOW_MS), "payload": value}
    with pytest.raises(TypeError):
        meteorjson.dumps(event)
    connector._get_pages = MagicMock(return_value=[[event]])
    route = intake.post("https://intake.test/batch", json=acknowledge_request)

    connector.next_batch(WINDOW_START, WINDOW_END)

    (sent,) = route.last_request.json()["jsons"]
    assert json.loads(sent) == event
    assert checkpoint(connector) == WINDOW_END.isoformat()


def test_starting_point_survives_a_restart_before_the_end_of_the_first_window(next_gen_connector, data_storage):
    connector, make_event = next_gen_connector
    connector.push_events_to_intakes = MagicMock(return_value=[])
    # Nothing is saved until the API answers: the user can still change `start_time`
    connector._get_pages = MagicMock(side_effect=AuthorizationError("error", "refused"))
    start, end = connector.stepper.start, connector.stepper.end
    with pytest.raises(AuthorizationError):
        connector.next_batch(start, end)
    assert checkpoint(connector) is None

    connector._get_pages = MagicMock(return_value=[[make_event("event-1", int(start.timestamp() * 1000))]])
    with pytest.raises(IncompletePushError):
        connector.next_batch(start, end)

    restarted = type(connector)(module=connector.module, data_path=data_storage)
    restarted.log = MagicMock()
    restarted.configuration = connector.configuration
    assert restarted.stepper.start == start


def test_starting_point_is_saved_when_stopped_during_the_first_request(next_gen_connector):
    connector, make_event = next_gen_connector

    def answer_and_stop(*args, **kwargs):
        connector._stop_event.set()
        return httpx.Response(200, json=page([make_event("event-1", IN_WINDOW_MS)], None))

    connector._client = MagicMock()
    connector._client.get.side_effect = answer_and_stop

    connector.next_batch(WINDOW_START, WINDOW_END)

    connector.push_events_to_intakes.assert_not_called()
    assert checkpoint(connector) == WINDOW_START.isoformat()


def test_accepted_events_are_not_sent_again_when_a_log_fails(next_gen_connector):
    connector, make_event = next_gen_connector
    connector._get_pages = MagicMock(return_value=[[make_event("event-1", IN_WINDOW_MS)]])
    # The SDK raises when it cannot send its logs
    connector.log = MagicMock(side_effect=RuntimeError("logs API unavailable"))
    with pytest.raises(RuntimeError):
        connector.next_batch(WINDOW_START, WINDOW_END)

    connector.log = MagicMock()
    connector.next_batch(WINDOW_START, WINDOW_END)

    assert pushed_event_ids(connector) == ["event-1"]


def test_discarded_events_are_reported_once(next_gen_connector):
    connector, make_event = next_gen_connector
    too_long = {**make_event("too-long", IN_WINDOW_MS), "padding": "x" * EVENT_BYTES_MAX_SIZE}
    connector._get_pages = MagicMock(return_value=[[too_long, make_event("event-1", IN_WINDOW_MS)]])
    connector.push_events_to_intakes = MagicMock(return_value=[])
    connector.put_discarded_events = MagicMock()

    for _ in range(3):
        with pytest.raises(IncompletePushError):
            connector.next_batch(WINDOW_START, WINDOW_END)

    connector.put_discarded_events.assert_called_once_with(intake_key=connector.configuration.intake_key, count=1)


def test_stop_during_the_last_page_completes_the_window(next_gen_connector):
    connector, make_event = next_gen_connector
    connector._client = MagicMock()
    connector._client.get.return_value = httpx.Response(200, json=page([make_event("event-1", IN_WINDOW_MS)], None))

    def acknowledge_and_stop(events):
        connector._stop_event.set()
        return acknowledge_all(events)

    connector.push_events_to_intakes = MagicMock(side_effect=acknowledge_and_stop)

    connector.next_batch(WINDOW_START, WINDOW_END)

    assert checkpoint(connector) == WINDOW_END.isoformat()


def test_run_waits_before_retrying_when_the_cache_cannot_be_saved(next_gen_connector):
    connector, _ = next_gen_connector
    connector.save_events_cache = MagicMock(side_effect=OSError("disk full"))

    run_windows(connector, IncompletePushError("refused"))

    assert backoff_delays(connector) == [2]


def test_serialize_event_only_escapes_the_lone_surrogates(trigger):
    serialized_event = trigger.serialize_event({"payload": "\ud800", "text": "é"})

    assert serialized_event == '{"payload":"\\ud800","text":"é"}'


def test_push_retries_are_shorter_than_the_ones_of_the_sdk_and_end_on_stop(trigger):
    policy = trigger._retry()

    assert policy.reraise is True
    assert not policy.stop(MagicMock(seconds_since_start=299))
    assert policy.stop(MagicMock(seconds_since_start=300))

    trigger._stop_event.set()
    assert policy.stop(MagicMock(seconds_since_start=0))
