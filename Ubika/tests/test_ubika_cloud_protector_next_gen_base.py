from datetime import datetime, timezone
from unittest.mock import MagicMock

import httpx
import meteorjson
import pytest
from respx import MockRouter

from ubika_modules import UbikaModule
from ubika_modules.connector_ubika_cloud_protector_traffic import UbikaCloudProtectorTrafficConnector
from ubika_modules.connector_ubika_cloud_protector_next_gen_alerts import (
    UbikaCloudProtectorNextGenAlertsConnector,
)
from ubika_modules.connector_ubika_cloud_protector_next_gen_base import (
    AuthorizationError,
    AuthorizationTimeoutError,
    FetchEventsException,
    UbikaCloudProtectorNextGenBaseConnector,
    UbikaCloudProtectorNextGenBaseConnectorConfiguration,
)
from ubika_modules.connector_ubika_cloud_protector_next_gen_traffic_logs import (
    UbikaCloudProtectorNextGenTrafficLogsConnector,
)


@pytest.fixture
def trigger(data_storage):
    module = UbikaModule()
    trigger = UbikaCloudProtectorNextGenBaseConnector(module=module, data_path=data_storage)
    trigger.log = MagicMock()
    trigger.log_exception = MagicMock()
    trigger.push_events_to_intakes = MagicMock()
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
    assert "evt-1" in trigger.events_cache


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
    connector.push_events_to_intakes = MagicMock()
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
