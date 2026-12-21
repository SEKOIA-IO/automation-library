from datetime import UTC, datetime, timedelta

import pytest
import requests_mock
from pydantic import ValidationError
from requests.exceptions import HTTPError

from secuserve_modules.connector_esecuremail_events import (
    MAX_TIME_RANGE,
    PUBLICATION_DELAY,
    WINDOW_STEP,
    ESecuremailEventsConfiguration,
)
from secuserve_modules.metrics import OUTCOMING_EVENTS

from .conftest import API_URL, set_cursor

EVENT_DELIVERED = (
    '{"message_id":"0c3d.00000000.abcde.0","client_ip":"198.51.100.161","stamp_queued":1727254241,'
    '"sender":"newsletter@example.com","subject":"Hello","message_size":87879,'
    '"recipient":"john.doe@example.net","stamp_filter":1727254241,"verdict":"valid","action":"pass",'
    '"delivery_status":"sent","antispam_score":1.2}'
)
EVENT_BLOCKED = (
    '{"message_id":"0a1b.00000000.abcde.0","client_ip":"203.0.113.7","stamp_queued":1727254300,'
    '"sender":"spammer@evil.example","subject":"Your invoice","message_size":4211,'
    '"recipient":"accounting@example.net","stamp_filter":1727254302,"verdict":"spam","action":"blocked",'
    '"antispam_score":18.4}'
)


def test_fetch_events_returns_one_event_per_line(connector):
    start = datetime(2024, 9, 25, 8, 0, tzinfo=UTC)
    end = start + timedelta(minutes=5)
    # the API truncated the period one minute before the requested end
    truncated_end = end - timedelta(minutes=1)

    with requests_mock.Mocker() as mock:
        mock.get(
            API_URL,
            text=f"{EVENT_DELIVERED}\n{EVENT_BLOCKED}\n",
            headers={"X-Query-End-Time": str(int(truncated_end.timestamp()))},
        )
        events, served_end = connector.fetch_events(start, end)

        assert events == [EVENT_DELIVERED, EVENT_BLOCKED]
        assert served_end == truncated_end

        # the connector drives the period itself and asks for the flat format
        query = mock.last_request.qs
        assert query["format"] == ["flat"]
        assert query["interval"] == ["2024-09-25t08:00:00z/2024-09-25t08:05:00z"]
        assert mock.last_request.headers["Authorization"] == "Bearer an-api-key"


def test_fetch_events_without_event(connector):
    start = datetime(2024, 9, 25, 8, 0, tzinfo=UTC)
    end = start + timedelta(minutes=5)

    with requests_mock.Mocker() as mock:
        mock.get(API_URL, text="", headers={"X-Query-End-Time": "1727254500"})
        events, _ = connector.fetch_events(start, end)

        assert events == []


@pytest.mark.parametrize("headers", [{}, {"X-Query-End-Time": "not-a-timestamp"}, {"X-Query-End-Time": str(10**20)}])
def test_fetch_events_rejects_an_unusable_served_bound(connector, headers):
    """Without a usable X-Query-End-Time header, nobody knows how far the API went."""
    start = datetime(2024, 9, 25, 8, 0, tzinfo=UTC)
    end = start + timedelta(minutes=5)

    with requests_mock.Mocker() as mock:
        mock.get(API_URL, text=f"{EVENT_DELIVERED}\n", headers=headers)

        with pytest.raises(ValueError, match="X-Query-End-Time"):
            connector.fetch_events(start, end)


def test_fetch_events_reads_a_fractional_served_bound(connector):
    start = datetime(2024, 9, 25, 8, 0, tzinfo=UTC)
    end = start + timedelta(hours=1)

    with requests_mock.Mocker() as mock:
        mock.get(API_URL, text="", headers={"X-Query-End-Time": f"{int(start.timestamp()) + 600}.5"})
        _, served_end = connector.fetch_events(start, end)

    assert served_end == start + timedelta(minutes=10)


def test_fetch_events_keeps_the_served_bound_within_the_period(connector):
    """A bound outside the requested period never moves the cursor backwards nor past the period."""
    start = datetime(2024, 9, 25, 8, 0, tzinfo=UTC)
    end = start + timedelta(minutes=5)

    with requests_mock.Mocker() as mock:
        before_start = int((start - timedelta(minutes=2)).timestamp())
        mock.get(API_URL, text="", headers={"X-Query-End-Time": str(before_start)})
        _, served_end = connector.fetch_events(start, end)
        assert served_end == start - WINDOW_STEP

        after_end = int((end + timedelta(minutes=2)).timestamp())
        mock.get(API_URL, text="", headers={"X-Query-End-Time": str(after_end)})
        _, served_end = connector.fetch_events(start, end)
        assert served_end == end


def test_fetch_events_rejects_an_invalid_api_key(connector):
    start = datetime(2024, 9, 25, 8, 0, tzinfo=UTC)
    end = start + timedelta(minutes=5)

    with requests_mock.Mocker() as mock:
        mock.get(API_URL, status_code=401, json={"error": "Access token is missing or invalid"})

        with pytest.raises(HTTPError, match="Authentication failed"):
            connector.fetch_events(start, end)


def test_next_time_range_is_capped_to_one_hour(connector):
    set_cursor(connector, datetime.now(UTC) - timedelta(days=1))
    start, end = connector.next_time_range()

    assert end - start == MAX_TIME_RANGE


def test_next_time_range_stops_before_the_publication_delay(connector):
    set_cursor(connector, datetime.now(UTC) - timedelta(seconds=30))

    assert connector.next_time_range() is None


def test_next_time_range_leaves_the_publication_delay_out(connector):
    set_cursor(connector, datetime.now(UTC) - timedelta(minutes=10))
    _, end = connector.next_time_range()

    assert end <= datetime.now(UTC) - PUBLICATION_DELAY


def test_next_batch_pushes_events_and_moves_the_cursor_forward(connector):
    set_cursor(connector, datetime.now(UTC) - timedelta(minutes=10))
    served_end = int((datetime.now(UTC) - timedelta(minutes=5)).timestamp())

    with requests_mock.Mocker() as mock:
        mock.get(
            API_URL,
            text=f"{EVENT_DELIVERED}\n{EVENT_BLOCKED}\n",
            headers={"X-Query-End-Time": str(served_end)},
        )
        catching_up = connector.next_batch()

    assert catching_up is False
    connector.push_events_to_intakes.assert_called_once_with(events=[EVENT_DELIVERED, EVENT_BLOCKED])
    # the bounds of the API are inclusive: the next window starts one second later
    assert connector.cursor.offset == datetime.fromtimestamp(served_end + 1, tz=UTC)


def test_next_batch_reports_it_is_still_catching_up(connector):
    start = datetime.now(UTC) - timedelta(days=1)
    set_cursor(connector, start)
    served_end = int((start + MAX_TIME_RANGE).timestamp())

    with requests_mock.Mocker() as mock:
        mock.get(API_URL, text="", headers={"X-Query-End-Time": str(served_end)})
        assert connector.next_batch() is True


def test_next_batch_without_a_new_period(connector):
    set_cursor(connector, datetime.now(UTC) - timedelta(seconds=30))

    assert connector.next_batch() is False
    connector.push_events_to_intakes.assert_not_called()


def test_next_batch_forwards_nothing_without_a_served_bound(connector):
    start = datetime.now(UTC) - timedelta(minutes=10)
    set_cursor(connector, start)

    with requests_mock.Mocker() as mock:
        mock.get(API_URL, text=f"{EVENT_DELIVERED}\n")

        with pytest.raises(ValueError):
            connector.next_batch()

    connector.push_events_to_intakes.assert_not_called()
    assert connector.cursor.offset == start


def test_events_are_pushed_by_chunks(connector):
    connector.push_events(["a", "b", "c"])

    assert connector.push_events_to_intakes.call_count == 2
    assert connector.push_events_to_intakes.call_args_list[0].kwargs == {"events": ["a", "b"]}
    assert connector.push_events_to_intakes.call_args_list[1].kwargs == {"events": ["c"]}


def test_forwarded_events_counts_what_the_intake_accepted(connector):
    """The SDK gives up on a chunk the intake keeps refusing, and returns fewer ids."""
    forwarded = OUTCOMING_EVENTS.labels(intake_key="an-intake-key")
    before = forwarded._value.get()
    connector.push_events_to_intakes.side_effect = [["id-a", "id-b"], []]

    connector.push_events(["a", "b", "c"])

    assert forwarded._value.get() - before == 2


def test_next_batch_waits_when_the_api_served_nothing(connector):
    """The API lags behind the cursor: the connector must not ask again right away."""
    start = datetime.now(UTC) - timedelta(hours=2)
    set_cursor(connector, start)
    lagging = int((start - timedelta(hours=1)).timestamp())

    with requests_mock.Mocker() as mock:
        mock.get(API_URL, text="", headers={"X-Query-End-Time": str(lagging)})
        assert connector.next_batch() is False

    assert connector.cursor.offset == start


def test_next_batch_keeps_the_cursor_on_api_error(connector):
    start = datetime.now(UTC) - timedelta(minutes=10)
    set_cursor(connector, start)

    with requests_mock.Mocker() as mock:
        mock.get(API_URL, status_code=503)

        with pytest.raises(HTTPError):
            connector.next_batch()

    connector.push_events_to_intakes.assert_not_called()
    assert connector.cursor.offset == start


def test_fetch_events_tolerates_an_undecodable_byte(connector):
    start = datetime(2024, 9, 25, 8, 0, tzinfo=UTC)
    end = start + timedelta(minutes=5)

    with requests_mock.Mocker() as mock:
        mock.get(
            API_URL,
            content=b'{"subject":"caf\xe9"}\n' + EVENT_BLOCKED.encode() + b"\n",
            headers={"X-Query-End-Time": str(int(end.timestamp()))},
        )
        events, _ = connector.fetch_events(start, end)

    assert events == ['{"subject":"caf\ufffd"}', EVENT_BLOCKED]


@pytest.mark.parametrize("field", ["frequency", "chunk_size"])
@pytest.mark.parametrize("value", [0, -1])
def test_configuration_rejects_a_non_positive_value(field, value):
    with pytest.raises(ValidationError):
        ESecuremailEventsConfiguration(intake_key="an-intake-key", **{field: value})
