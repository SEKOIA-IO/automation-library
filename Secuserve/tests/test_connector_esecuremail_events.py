import io
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
import requests_mock
from pydantic import ValidationError
from requests.exceptions import HTTPError

from secuserve_modules import connector_esecuremail_events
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

START = datetime(2024, 9, 25, 8, 0, tzinfo=UTC)
END = START + timedelta(minutes=5)


def epoch(moment: datetime) -> str:
    return str(int(moment.timestamp()))


def pushed_chunks(connector) -> list[list[str]]:
    return [call.kwargs["events"] for call in connector.push_events_to_intakes.call_args_list]


def pushed_events(connector) -> list[str]:
    return [event for chunk in pushed_chunks(connector) for event in chunk]


def test_collect_period_sends_the_period_and_the_api_key(connector):
    with requests_mock.Mocker() as mock:
        mock.get(API_URL, text="", headers={"X-Query-End-Time": epoch(END)})
        connector.collect_period(START, END)

        # the connector drives the period itself and asks for the flat format
        query = mock.last_request.qs
        assert query["format"] == ["flat"]
        assert query["interval"] == ["2024-09-25t08:00:00z/2024-09-25t08:05:00z"]
        assert mock.last_request.headers["Authorization"] == "Bearer an-api-key"


@pytest.mark.parametrize(
    ("content", "expected_events"),
    [
        pytest.param(
            f"{EVENT_DELIVERED}\n{EVENT_BLOCKED}\n".encode(), [EVENT_DELIVERED, EVENT_BLOCKED], id="two-events"
        ),
        pytest.param(f"\n{EVENT_DELIVERED}\n\n".encode(), [EVENT_DELIVERED], id="blank-lines-skipped"),
        pytest.param(b"", [], id="no-event"),
        pytest.param(
            b'{"subject":"caf\xe9"}\n' + EVENT_BLOCKED.encode() + b"\n",
            ['{"subject":"caf�"}', EVENT_BLOCKED],
            id="undecodable-byte-replaced",
        ),
    ],
)
def test_collect_period_forwards_one_event_per_line(connector, content, expected_events):
    with requests_mock.Mocker() as mock:
        mock.get(API_URL, content=content, headers={"X-Query-End-Time": epoch(END)})
        collected, _ = connector.collect_period(START, END)

    assert collected == len(expected_events)
    assert pushed_events(connector) == expected_events


@pytest.mark.parametrize(
    ("header", "expected_served_end"),
    [
        pytest.param(epoch(END - timedelta(minutes=1)), END - timedelta(minutes=1), id="truncated-by-the-api"),
        pytest.param(epoch(END), END, id="whole-period"),
        pytest.param(f"{epoch(START + timedelta(minutes=2))}.5", START + timedelta(minutes=2), id="fractional-epoch"),
        # a bound outside the period never moves the cursor backwards nor past the period
        pytest.param(epoch(START - timedelta(minutes=2)), START - WINDOW_STEP, id="before-the-start"),
        pytest.param(epoch(END + timedelta(minutes=2)), END, id="after-the-end"),
    ],
)
def test_collect_period_reads_the_served_bound(connector, header, expected_served_end):
    with requests_mock.Mocker() as mock:
        mock.get(API_URL, text="", headers={"X-Query-End-Time": header})
        _, served_end = connector.collect_period(START, END)

    assert served_end == expected_served_end


@pytest.mark.parametrize(
    "cursor_age",
    [
        pytest.param(timedelta(seconds=0), id="cursor-at-now"),
        pytest.param(timedelta(seconds=30), id="within-the-delay"),
        pytest.param(PUBLICATION_DELAY - timedelta(seconds=10), id="just-before-the-delay"),
    ],
)
def test_next_time_range_waits_for_the_publication_delay(connector, cursor_age):
    set_cursor(connector, datetime.now(UTC) - cursor_age)

    assert connector.next_time_range() is None


@pytest.mark.parametrize(
    ("cursor_age", "capped"),
    [
        pytest.param(timedelta(minutes=10), False, id="up-to-the-publication-delay"),
        pytest.param(timedelta(days=1), True, id="capped-to-one-hour"),
    ],
)
def test_next_time_range_starts_at_the_cursor(connector, cursor_age, capped):
    cursor = datetime.now(UTC) - cursor_age
    set_cursor(connector, cursor)

    start, end = connector.next_time_range()

    assert start == cursor
    assert end <= datetime.now(UTC) - PUBLICATION_DELAY
    assert (end - start == MAX_TIME_RANGE) is capped


@pytest.mark.parametrize(
    ("cursor_age", "served_offset", "body", "expected_catching_up"),
    [
        pytest.param(
            timedelta(minutes=10),
            timedelta(minutes=5),
            f"{EVENT_DELIVERED}\n{EVENT_BLOCKED}\n",
            False,
            id="up-to-date",
        ),
        pytest.param(timedelta(days=1), MAX_TIME_RANGE, "", True, id="still-catching-up"),
        # less than an hour is left after this period: it is collected right away as well
        pytest.param(timedelta(minutes=90), MAX_TIME_RANGE, "", True, id="partial-period-left"),
        # the API truncated a full period: what it did not serve is asked for right away
        pytest.param(timedelta(days=1), timedelta(minutes=30), "", True, id="truncated-by-the-api"),
        # the API lags behind the cursor: the connector must not ask again right away
        pytest.param(timedelta(hours=2), -timedelta(hours=1), "", False, id="api-served-nothing"),
    ],
)
def test_next_batch_forwards_the_events_and_moves_the_cursor(
    connector, cursor_age, served_offset, body, expected_catching_up
):
    cursor = (datetime.now(UTC) - cursor_age).replace(microsecond=0)
    set_cursor(connector, cursor)
    served_end = cursor + served_offset

    with requests_mock.Mocker() as mock:
        mock.get(API_URL, text=body, headers={"X-Query-End-Time": epoch(served_end)})
        catching_up = connector.next_batch()

    assert catching_up is expected_catching_up

    events = body.splitlines()
    if events:
        connector.push_events_to_intakes.assert_called_once_with(events=events)
    else:
        connector.push_events_to_intakes.assert_not_called()

    # the bounds of the API are inclusive: the next period starts one second after the
    # served bound, and the cursor never moves backwards
    assert connector.cursor.offset == max(cursor, served_end + WINDOW_STEP)


def test_next_batch_without_a_new_period(connector):
    set_cursor(connector, datetime.now(UTC) - timedelta(seconds=30))

    with requests_mock.Mocker() as mock:
        assert connector.next_batch() is False
        assert mock.call_count == 0

    connector.push_events_to_intakes.assert_not_called()


@pytest.mark.parametrize(
    ("response", "error", "match"),
    [
        pytest.param({"status_code": 401}, HTTPError, "Authentication failed", id="invalid-api-key"),
        pytest.param({"status_code": 503}, HTTPError, "503", id="api-error"),
        # without a usable X-Query-End-Time header, nobody knows how far the API went
        pytest.param({"headers": {}}, ValueError, "X-Query-End-Time", id="missing-served-bound"),
        pytest.param(
            {"headers": {"X-Query-End-Time": "not-a-timestamp"}}, ValueError, "X-Query-End-Time", id="unreadable-bound"
        ),
        pytest.param(
            {"headers": {"X-Query-End-Time": str(10**20)}}, ValueError, "X-Query-End-Time", id="out-of-range-bound"
        ),
    ],
)
def test_next_batch_fails_without_moving_the_cursor(connector, response, error, match):
    cursor = datetime.now(UTC) - timedelta(minutes=10)
    set_cursor(connector, cursor)

    with requests_mock.Mocker() as mock:
        mock.get(API_URL, text=f"{EVENT_DELIVERED}\n", **response)

        with pytest.raises(error, match=match):
            connector.next_batch()

    connector.push_events_to_intakes.assert_not_called()
    assert connector.cursor.offset == cursor


@pytest.mark.parametrize(
    ("events", "expected_chunks"),
    [
        pytest.param([], [], id="nothing"),
        pytest.param(["a"], [["a"]], id="partial-chunk"),
        pytest.param(["a", "b", "c", "d"], [["a", "b"], ["c", "d"]], id="full-chunks"),
        pytest.param(["a", "b", "c"], [["a", "b"], ["c"]], id="trailing-partial-chunk"),
    ],
)
def test_collect_period_forwards_by_chunks(connector, events, expected_chunks):
    """`chunk_size` is 2: the response is forwarded as it is read, one chunk at a time."""
    with requests_mock.Mocker() as mock:
        mock.get(API_URL, text="".join(f"{event}\n" for event in events), headers={"X-Query-End-Time": epoch(END)})
        collected, _ = connector.collect_period(START, END)

    assert collected == len(events)
    assert pushed_chunks(connector) == expected_chunks


class TrackedBody(io.BytesIO):
    """Response body that tells how much of it was read so far."""

    consumed = 0

    def read(self, size: int | None = -1) -> bytes:
        data = super().read(size)
        self.consumed += len(data)
        return data

    def readinto(self, buffer) -> int:  # type: ignore[override]
        read = super().readinto(buffer)
        self.consumed += read
        return read


def test_collect_period_forwards_before_reading_the_whole_response(connector):
    """Only one chunk is held in memory: the first one leaves before the end of the body is read."""
    events = [f'{{"message_id":"{index}","padding":"{"x" * 1000}"}}' for index in range(10)]
    content = "".join(f"{event}\n" for event in events).encode()
    body = TrackedBody(content)
    consumed_at_each_push = []

    def push(events):
        consumed_at_each_push.append(body.consumed)
        return [f"id-{event}" for event in events]

    connector.push_events_to_intakes.side_effect = push

    with requests_mock.Mocker() as mock:
        mock.get(API_URL, body=body, headers={"X-Query-End-Time": epoch(END)})
        collected, _ = connector.collect_period(START, END)

    assert collected == len(events)
    assert pushed_events(connector) == events
    assert consumed_at_each_push[0] < len(content)


def test_next_batch_keeps_the_cursor_when_forwarding_fails_halfway(connector):
    """Chunks already forwarded are forwarded again with the period: no event is skipped."""
    cursor = datetime.now(UTC) - timedelta(minutes=10)
    set_cursor(connector, cursor)
    connector.push_events_to_intakes.side_effect = [["id-a", "id-b"], RuntimeError("intake down")]

    with requests_mock.Mocker() as mock:
        mock.get(API_URL, text="a\nb\nc\n", headers={"X-Query-End-Time": epoch(datetime.now(UTC))})

        with pytest.raises(RuntimeError, match="intake down"):
            connector.next_batch()

    assert pushed_chunks(connector) == [["a", "b"], ["c"]]
    assert connector.cursor.offset == cursor


@pytest.mark.parametrize(
    ("acknowledged", "expected_forwarded"),
    [
        pytest.param([["id-a", "id-b"], ["id-c"]], 3, id="all-accepted"),
        # the SDK gives up on a chunk the intake keeps refusing, and returns fewer ids
        pytest.param([["id-a", "id-b"], []], 2, id="chunk-refused"),
        pytest.param([[], []], 0, id="all-refused"),
    ],
)
def test_forwarded_events_counts_what_the_intake_accepted(connector, acknowledged, expected_forwarded):
    forwarded = OUTCOMING_EVENTS.labels(intake_key="an-intake-key")
    before = forwarded._value.get()
    connector.push_events_to_intakes.side_effect = acknowledged

    connector.push_events(["a", "b"])
    connector.push_events(["c"])

    assert forwarded._value.get() - before == expected_forwarded


@pytest.mark.parametrize("field", ["frequency", "chunk_size"])
@pytest.mark.parametrize("value", [0, -1])
def test_configuration_rejects_a_non_positive_value(field, value):
    with pytest.raises(ValidationError):
        ESecuremailEventsConfiguration(intake_key="an-intake-key", **{field: value})


@pytest.mark.parametrize(
    ("batches", "expected_calls", "expected_failures"),
    [
        pytest.param([False], 1, 0, id="up-to-date"),
        pytest.param([True, True, False], 3, 0, id="catches-up-without-waiting"),
        pytest.param([RuntimeError("API down")], 1, 1, id="error-logged"),
        pytest.param([True, RuntimeError("API down")], 2, 1, id="error-while-catching-up"),
    ],
)
def test_run_collects_until_up_to_date_then_waits(connector, monkeypatch, batches, expected_calls, expected_failures):
    # an exception in the list is raised by the mock instead of being returned
    connector.next_batch = MagicMock(side_effect=batches)
    sleeps = []

    def sleep(seconds):
        # a single cycle: the connector is stopped during its first wait
        sleeps.append(seconds)
        connector.stop()

    monkeypatch.setattr(connector_esecuremail_events.time, "sleep", sleep)

    connector.run()

    assert connector.next_batch.call_count == expected_calls
    assert sleeps == [connector.configuration.frequency]
    assert connector.log_exception.call_count == expected_failures


def test_run_stops_while_catching_up(connector, monkeypatch):
    def next_batch():
        # the connector is stopped while it is still behind
        connector.stop()
        return True

    connector.next_batch = next_batch
    sleeps: list[int] = []
    monkeypatch.setattr(connector_esecuremail_events.time, "sleep", sleeps.append)

    connector.run()

    assert sleeps == [connector.configuration.frequency]
    connector.log_exception.assert_not_called()
