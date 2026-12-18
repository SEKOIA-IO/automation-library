from unittest.mock import MagicMock, Mock, patch

import meteorjson
import pytest
import requests
import requests_mock

from trendmicro_modules import TrendMicroModule
from trendmicro_modules.helpers import unixtime_to_iso8601
from trendmicro_modules.trigger_email_sec import TrendMicroEmailSecurityConnector, TrendMicroWorker


@pytest.fixture
def trigger(symphony_storage):
    module = TrendMicroModule()
    trigger = TrendMicroEmailSecurityConnector(module=module, data_path=symphony_storage)

    trigger.push_events_to_intakes = MagicMock()
    trigger.configuration = {
        "service_url": "api.tmes.trendmicro.eu",
        "username": "johndoe",
        "api_key": "01234556789abcdef",
        "intake_key": "intake_key",
    }

    trigger.send_event = MagicMock()
    trigger.log = MagicMock()
    trigger.log_exception = MagicMock()

    return trigger


@pytest.fixture
def response_message():
    return {
        "nextToken": "Lu2XNNHim8CZpKoJEJKREJj6jpojvvROIwMK6xL+zILf8DsPpkW5W8/XhJiWH5tsJh8VrkdCIvpmJPEd71JKaUVoxTzDTU8/3RZVvYMfxzSyGIl2XYpWj9Qo+wigLGpHY4w==",
        "logs": [
            {
                "genTime": "2020-11-25T06:53:19Z",
                "timestamp": "2020-11-25T06:53:18Z",
                "deliveryTime": "2020-11-25T06:53:28Z",
                "sender": "sender@example.com",
                "direction": "in",
                "messageID": "<7bebfeb6-f035-451f-8c4f-3377ab457b07@atl1s07mta2135.xt.local>",
                "subject": "response sample",
                "size": 66390,
                "mailID": "73173f80-2e0e-46df-b2dc-a62e80167067",
                "recipient": "rcpt@example.com",
                "action": "Delivered",
                "tlsInfo": "upstreamTLS: TLS 1.2; downstreamTLS: TLS 1.2",
                "headerFrom": "header_sender@example.com",
                "headerTo": ["header_rcpt1@example.com", "header_rcpt2@example.com", "header_rcpt3@example.com"],
                "senderIP": "1.1.1.1",
                "deliveredTo": "2.2.2.2",
                "attachments": [
                    {
                        "fileName": "test1.zip",
                        "sha256": "f78960148721b59dcb563b9964a4d47e2a834a4259f46cd12db7c1cfe82ff32e",
                    },
                    {
                        "fileName": "test2.zip",
                        "sha256": "329436266f3927e89ea961e26855c8bd1f51401d92babd6627e493295376daf5",
                    },
                ],
                "embeddedUrls": ["http://example1.com", "http://example2.com"],
                "details": "250 2.0.0 Ok: queued as 3CBEFC0811",
            }
        ],
    }


@pytest.fixture
def response_message_empty():
    return b""


def test_service_url_normalization(trigger):
    # Without schema and with trailing slash
    trigger.configuration.service_url = "api.tmes.trendmicro.eu/"
    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    assert consumer.service_url == "https://api.tmes.trendmicro.eu"

    # With incorrect schema and with trailing slash
    trigger.configuration.service_url = "http://api.tmes.trendmicro.eu/"
    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    assert consumer.service_url == "https://api.tmes.trendmicro.eu"

    # With correct schema and with trailing slash
    trigger.configuration.service_url = "https://api.tmes.trendmicro.eu/"
    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    assert consumer.service_url == "https://api.tmes.trendmicro.eu"


def test_start_consumers(trigger):
    with patch("trendmicro_modules.trigger_email_sec.TrendMicroWorker.start") as mock_start:
        consumers = trigger.start_consumers()

        assert "accepted_traffic" in consumers
        assert "blocked_traffic" in consumers
        assert mock_start.called


def test_supervise_consumers(trigger):
    with patch("trendmicro_modules.trigger_email_sec.TrendMicroWorker.start") as mock_start:
        consumers = {
            "param_set_1": Mock(**{"is_alive.return_value": False, "running": True}),
            "param_set_2": None,
            "param_set_3": Mock(**{"is_alive.return_value": True, "running": True}),
            "param_set_4": Mock(**{"is_alive.return_value": False, "running": False}),
        }

        trigger.supervise_consumers(consumers)
        assert mock_start.call_count == 2


def test_stop_consumers(trigger):
    with patch("trendmicro_modules.trigger_email_sec.TrendMicroWorker.start") as mock_start:
        consumers = {
            "param_set_1": Mock(**{"is_alive.return_value": False}),
            "param_set_2": None,
            "param_set_3": Mock(**{"is_alive.return_value": False}),
            "param_set_4": Mock(**{"is_alive.return_value": True}),
        }

        trigger.stop_consumers(consumers)

        offline_consumer = consumers.get("param_set_4")
        assert offline_consumer is not None
        assert offline_consumer.stop.called


URL = "https://api.tmes.trendmicro.eu/api/v1/log/mailtrackinglog"
NOW = 1793016000
DELAY = TrendMicroWorker.LATE_EVENTS_DELAY
PAGE_ERROR = {"status_code": 500, "text": "Internal Server Error"}


class Clock:
    def __init__(self, now: int):
        self.now = now
        self.sleep = MagicMock()


@pytest.fixture
def clock():
    """Freeze the clock of the connector (the 72-hour retention limit depends on it) and skip its sleeps"""
    frozen = Clock(NOW)
    with (
        patch("trendmicro_modules.trigger_email_sec.time.time", side_effect=lambda: frozen.now),
        patch("trendmicro_modules.trigger_email_sec.time.sleep", frozen.sleep),
    ):
        yield frozen


def test_saving_checkpoint(trigger, clock):
    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")

    # without checkpoint, collect the 5 minutes before the delay for late events
    assert consumer.get_last_timestamp() == NOW - DELAY - 5 * 60

    consumer.set_last_timestamp(last_timestamp=NOW)
    assert consumer.get_last_timestamp() == NOW

    # the API keeps 72 hours of logs
    consumer.set_last_timestamp(last_timestamp=0)
    assert consumer.get_last_timestamp() == NOW - 72 * 3600


def test_fetch_event(trigger, response_message):
    start_time = 1666711174.0
    with (
        requests_mock.Mocker() as mock_requests,
        patch(
            "trendmicro_modules.trigger_email_sec.TrendMicroWorker.get_last_timestamp",
            return_value=int(start_time) - DELAY - 60,
        ),
        patch("trendmicro_modules.trigger_email_sec.TrendMicroWorker.set_last_timestamp"),
        patch("trendmicro_modules.trigger_email_sec.time") as mock_time,
    ):
        mock_requests.get(
            URL,
            # the first page has a nextToken; the second one, without nextToken, ends the window
            [{"status_code": 200, "json": response_message}, {"status_code": 200, "json": {"logs": []}}],
        )

        batch_duration = 16  # the batch lasts 16 seconds
        end_time = start_time + batch_duration
        mock_time.time.side_effect = [
            start_time,  # 1st batch start
            start_time,  # 1st window end
            start_time,  # 1st events lag measurement
            end_time,  # 1st batch end
            end_time,  # 2nd batch start
            end_time,  # 2nd window end
            end_time + batch_duration,  # 2nd batch end
        ]

        consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
        consumer.next_batch()
        mock_time.sleep.assert_called_once_with(44)
        consumer.next_batch()

        assert trigger.push_events_to_intakes.call_count == 1


def test_fetch_empty_content(trigger, response_message_empty):
    start_time = 1666711174.0
    with (
        requests_mock.Mocker() as mock_requests,
        patch(
            "trendmicro_modules.trigger_email_sec.TrendMicroWorker.get_last_timestamp",
            return_value=int(start_time) - DELAY - 60,
        ),
        patch("trendmicro_modules.trigger_email_sec.TrendMicroWorker.set_last_timestamp"),
        patch("trendmicro_modules.trigger_email_sec.time") as mock_time,
    ):
        mock_requests.get(URL, [{"status_code": 204, "content": response_message_empty}])
        mock_time.time.side_effect = [start_time, start_time, start_time]

        consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
        consumer.next_batch()

        assert trigger.push_events_to_intakes.call_count == 0
        mock_time.sleep.assert_called_once_with(60)


def build_log(mail_id: str, gen_time: int) -> dict:
    return {
        "genTime": unixtime_to_iso8601(gen_time),
        "messageID": f"<{mail_id}@example.com>",
        "mailID": mail_id,
        "action": "Delivered",
        "sender": "sender@example.com",
        "recipient": "rcpt@example.com",
    }


def pushed_events(trigger) -> list[dict]:
    return [
        meteorjson.loads(event)
        for call in trigger.push_events_to_intakes.call_args_list
        for event in call.kwargs["events"]
    ]


def pushed_mail_ids(trigger) -> list[str]:
    return [event["mailID"] for event in pushed_events(trigger)]


def recent_mail_ids(consumer) -> list[str]:
    return sorted(event["mailID"] for event in consumer.get_recent_pushed_events())


@pytest.fixture
def paginated_responses(clock):
    checkpoint = NOW - 1800
    # the window ends LATE_EVENTS_DELAY before now; two logs are in its last second
    window_end = NOW - DELAY
    # logs are deliberately not sorted by genTime: the most recent one is on the first page
    pages = [
        {
            "nextToken": "token%2Fpage2",
            "logs": [build_log("mail-1", checkpoint + 10), build_log("mail-2", window_end)],
        },
        {
            "nextToken": "token%2Fpage3",
            "logs": [build_log("mail-3", checkpoint + 20), build_log("mail-4", checkpoint + 30)],
        },
        {
            "logs": [build_log("mail-5", window_end), build_log("mail-6", checkpoint + 40)],
        },
    ]
    return checkpoint, window_end, pages


def test_fetch_all_pages(trigger, paginated_responses, clock):
    checkpoint, window_end, pages = paginated_responses

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, [{"status_code": 200, "json": page} for page in pages])
        consumer.next_batch()

        # all the pages of the window were requested, following the nextToken
        assert mock_requests.call_count == 3
        assert mock_requests.request_history[0].qs["start"] == [unixtime_to_iso8601(checkpoint).lower()]
        assert mock_requests.request_history[0].qs["end"] == [unixtime_to_iso8601(window_end).lower()]
        assert "token" not in mock_requests.request_history[0].qs
        assert mock_requests.request_history[1].qs["token"] == ["token/page2"]
        assert mock_requests.request_history[2].qs["token"] == ["token/page3"]

    assert trigger.push_events_to_intakes.call_count == 3
    assert sorted(pushed_mail_ids(trigger)) == ["mail-1", "mail-2", "mail-3", "mail-4", "mail-5", "mail-6"]

    # the checkpoint is the end of the window, and only the events of its last second are remembered
    assert consumer.get_last_timestamp() == window_end
    assert recent_mail_ids(consumer) == ["mail-2", "mail-5"]

    # one minute later, the next window starts from the checkpoint, inclusive: the events of this second are
    # returned again, with a new one in the same second and one at the end of the new window
    trigger.push_events_to_intakes.reset_mock()
    clock.now += 60
    next_page = {
        "logs": [
            build_log("mail-5", window_end),
            build_log("mail-2", window_end),
            build_log("mail-7", window_end),
            build_log("mail-8", window_end + 60),
        ]
    }
    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, status_code=200, json=next_page)
        consumer.next_batch()

        assert mock_requests.last_request.qs["start"] == [unixtime_to_iso8601(window_end).lower()]
        assert mock_requests.last_request.qs["end"] == [unixtime_to_iso8601(window_end + 60).lower()]

    # the events already pushed are skipped
    assert pushed_mail_ids(trigger) == ["mail-7", "mail-8"]
    assert consumer.get_last_timestamp() == window_end + 60
    assert recent_mail_ids(consumer) == ["mail-8"]


def test_late_indexed_log_is_collected_whatever_the_gen_time_of_the_other_logs(trigger, clock):
    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(NOW - DELAY - 60)

    # a run at NOW collects up to NOW - DELAY, even though a log of its last second was returned
    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, status_code=200, json={"logs": [build_log("mail-1", NOW - DELAY)]})
        consumer.next_batch()

    assert consumer.get_last_timestamp() == NOW - DELAY

    # a log generated at NOW - 120 is indexed by the API at NOW + 60: the window containing it is collected later
    clock.now = NOW + 180
    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, status_code=200, json={"logs": [build_log("mail-2", NOW - 120)]})
        consumer.next_batch()

        assert mock_requests.last_request.qs["start"] == [unixtime_to_iso8601(NOW - DELAY).lower()]
        assert mock_requests.last_request.qs["end"] == [unixtime_to_iso8601(NOW - 120).lower()]

    assert pushed_mail_ids(trigger) == ["mail-1", "mail-2"]
    assert consumer.get_last_timestamp() == NOW - 120


def test_logs_beyond_the_window_end_do_not_move_the_checkpoint_past_it(trigger, clock):
    checkpoint = NOW - DELAY - 60
    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    # the API returns a log newer than the requested end
    newer_log = build_log("mail-2", NOW - 10)
    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, status_code=200, json={"logs": [build_log("mail-1", checkpoint + 10), newer_log]})
        consumer.next_batch()

    assert consumer.get_last_timestamp() == NOW - DELAY
    # it is remembered, so that it isn't pushed again when its window is collected
    assert recent_mail_ids(consumer) == ["mail-2"]

    # an empty window before the one of this log doesn't forget it
    clock.now = NOW + 60
    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, status_code=200, json={"logs": []})
        consumer.next_batch()

    assert consumer.get_last_timestamp() == NOW + 60 - DELAY
    assert recent_mail_ids(consumer) == ["mail-2"]

    clock.now = NOW + DELAY
    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, status_code=200, json={"logs": [newer_log]})
        consumer.next_batch()

    assert pushed_mail_ids(trigger) == ["mail-1", "mail-2"]
    # once behind the checkpoint, it is forgotten
    assert consumer.get_last_timestamp() == NOW
    assert consumer.get_recent_pushed_events() == []


def test_logs_without_a_valid_gen_time_are_pushed_once(trigger, clock):
    checkpoint = NOW - DELAY - 60
    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    without_gen_time = build_log("mail-1", checkpoint)
    del without_gen_time["genTime"]
    invalid_gen_time = build_log("mail-2", checkpoint) | {"genTime": "not a date"}
    pages = [
        {"nextToken": "token%2Fpage2", "logs": [without_gen_time, invalid_gen_time]},
        {"logs": [build_log("mail-3", checkpoint + 10)]},
    ]

    # the second page fails: the first one must be remembered despite the missing or invalid genTime
    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, [{"status_code": 200, "json": pages[0]}, PAGE_ERROR])
        consumer.next_batch()

    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, [{"status_code": 200, "json": page} for page in pages])
        consumer.next_batch()

    assert pushed_mail_ids(trigger) == ["mail-1", "mail-2", "mail-3"]
    assert consumer.get_last_timestamp() == NOW - DELAY


def test_checkpoint_not_moved_when_a_page_fails(trigger, paginated_responses):
    checkpoint, _window_end, pages = paginated_responses

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, [{"status_code": 200, "json": pages[0]}, PAGE_ERROR])
        consumer.next_batch()

    assert trigger.push_events_to_intakes.call_count == 1
    # the second page was not collected: the window must be collected again on the next run
    assert consumer.get_last_timestamp() == checkpoint
    assert consumer.get_recent_pushed_events() == []


def test_first_window_is_retried_from_the_same_start_when_a_page_fails(trigger, clock):
    first_start = NOW - DELAY - 5 * 60
    first_page = {"nextToken": "token%2Fpage2", "logs": [build_log("mail-1", first_start + 200)]}

    # no checkpoint yet: the first window covers the 5 minutes before the delay, and its second page fails
    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, [{"status_code": 200, "json": first_page}, PAGE_ERROR])
        consumer.next_batch()

        assert mock_requests.request_history[0].qs["start"] == [unixtime_to_iso8601(first_start).lower()]
        assert consumer.get_last_timestamp() == first_start

    # two minutes later, the retry must start from the same lower bound, not from a new "5 minutes ago"
    clock.now = NOW + 120
    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, status_code=200, json={"logs": [build_log("mail-1", first_start + 200)]})
        consumer.next_batch()

        assert mock_requests.request_history[0].qs["start"] == [unixtime_to_iso8601(first_start).lower()]

    assert pushed_mail_ids(trigger) == ["mail-1"]
    assert consumer.get_last_timestamp() == NOW + 120 - DELAY


def test_empty_page_with_next_token_does_not_end_the_window(trigger, clock):
    checkpoint = NOW - 1800
    pages = [
        {"nextToken": "token%2Fpage2", "logs": [build_log("mail-1", checkpoint + 100)]},
        {"nextToken": "token%2Fpage3", "logs": []},
        {"logs": [build_log("mail-2", checkpoint + 10)]},
    ]

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, [{"status_code": 200, "json": page} for page in pages])
        consumer.next_batch()

    assert mock_requests.call_count == 3
    assert pushed_mail_ids(trigger) == ["mail-1", "mail-2"]
    assert consumer.get_last_timestamp() == NOW - DELAY


def test_logs_of_the_same_mail_are_not_deduplicated(trigger, clock):
    checkpoint = NOW - 1800
    deferred_first = build_log("mail-1", checkpoint + 10) | {"action": "Deferred"}
    deferred_again = build_log("mail-1", checkpoint + 70) | {"action": "Deferred"}
    other_recipient = build_log("mail-1", checkpoint + 70) | {"action": "Deferred", "recipient": "other@example.com"}
    pages = [
        {"nextToken": "token%2Fpage2", "logs": [deferred_first, deferred_again]},
        {"logs": [other_recipient, deferred_again]},
    ]

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, [{"status_code": 200, "json": page} for page in pages])
        consumer.next_batch()

    # the three distinct logs are pushed, the true duplicate of the second page is skipped
    assert pushed_events(trigger) == [deferred_first, deferred_again, other_recipient]


def test_legacy_recent_pushed_events_do_not_drop_distinct_logs(trigger, clock):
    checkpoint = NOW - DELAY - 60
    boundary_log = build_log("mail-1", checkpoint) | {"action": "Deferred"}
    later_deferral = build_log("mail-1", checkpoint + 60) | {"action": "Deferred"}
    other_recipient = later_deferral | {"recipient": "other@example.com"}

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)
    # cache written by a previous version of the connector, without recipient and genTime
    with trigger.context as cache:
        cache["accepted_traffic"]["recent_pushed_events"] = [
            {"mailID": "mail-1", "messageID": "<mail-1@example.com>", "action": "Deferred"}
        ]

    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, status_code=200, json={"logs": [boundary_log, later_deferral, other_recipient]})
        consumer.next_batch()

    # the logs sharing the legacy key are not dropped; the boundary log is pushed again once
    assert pushed_events(trigger) == [boundary_log, later_deferral, other_recipient]
    assert consumer.get_last_timestamp() == checkpoint + 60
    assert consumer.get_recent_pushed_events() == [
        TrendMicroWorker.get_event_metadata(later_deferral),
        TrendMicroWorker.get_event_metadata(other_recipient),
    ]


def test_retries_of_an_incomplete_window_do_not_push_the_same_pages_again(trigger, paginated_responses):
    checkpoint, window_end, pages = paginated_responses

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    # the second page keeps failing: the first one is pushed only once over the retries
    for _ in range(3):
        with requests_mock.Mocker() as mock_requests:
            mock_requests.get(URL, [{"status_code": 200, "json": pages[0]}, PAGE_ERROR])
            consumer.next_batch()

        assert mock_requests.call_count == 2
        assert consumer.get_last_timestamp() == checkpoint

    assert pushed_mail_ids(trigger) == ["mail-1", "mail-2"]
    trigger.log.assert_any_call(
        message="accepted_traffic: Failed to fetch the next page of events. The window will be retried",
        level="warning",
    )

    # the API recovers: only the remaining pages are pushed and the checkpoint covers the whole window
    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, [{"status_code": 200, "json": page} for page in pages])
        consumer.next_batch()

    assert pushed_mail_ids(trigger) == ["mail-1", "mail-2", "mail-3", "mail-4", "mail-5", "mail-6"]
    assert consumer.get_last_timestamp() == window_end
    assert recent_mail_ids(consumer) == ["mail-2", "mail-5"]
    assert consumer.incomplete_window_events == []


def test_empty_body_behind_a_next_token_does_not_end_the_window(trigger, paginated_responses):
    checkpoint, window_end, pages = paginated_responses

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, [{"status_code": 200, "json": pages[0]}, {"status_code": 200, "content": b""}])
        consumer.next_batch()

    # the remaining pages may not have been read: the checkpoint doesn't move past them
    assert consumer.all_pages_fetched is False
    assert consumer.get_last_timestamp() == checkpoint
    assert consumer.get_recent_pushed_events() == []
    trigger.log.assert_any_call(
        message="accepted_traffic: Empty response for the next page of events. The window will be retried",
        level="warning",
    )

    # the window is collected again, without pushing the first page twice
    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, [{"status_code": 200, "json": page} for page in pages])
        consumer.next_batch()

    assert pushed_mail_ids(trigger) == ["mail-1", "mail-2", "mail-3", "mail-4", "mail-5", "mail-6"]
    assert consumer.get_last_timestamp() == window_end


def test_first_page_error_does_not_mark_the_window_as_complete(trigger, clock):
    checkpoint = NOW - 1800

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, **PAGE_ERROR)
        consumer.next_batch()

    assert consumer.all_pages_fetched is False
    assert trigger.push_events_to_intakes.call_count == 0
    assert consumer.get_last_timestamp() == checkpoint
    # the error isn't reported as "no events", and the next attempt only waits for the batch delay
    logged_messages = [call.kwargs["message"] for call in trigger.log.call_args_list]
    assert not any("No events to forward" in message for message in logged_messages)
    clock.sleep.assert_called_once()


def test_backlog_is_collected_over_bounded_windows(trigger, clock):
    window = TrendMicroWorker.MAX_WINDOW_DURATION
    collection_limit = NOW - DELAY
    checkpoint = collection_limit - 3 * window - 600  # three full windows, then a last one

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    with requests_mock.Mocker() as mock_requests:
        # 1st window: bounded to MAX_WINDOW_DURATION, with an event early in the window
        mock_requests.get(URL, status_code=200, json={"logs": [build_log("mail-1", checkpoint + 60)]})
        consumer.next_batch()

        assert mock_requests.last_request.qs["start"] == [unixtime_to_iso8601(checkpoint).lower()]
        assert mock_requests.last_request.qs["end"] == [unixtime_to_iso8601(checkpoint + window).lower()]
        # the checkpoint is saved at the end of the window, not at the event
        assert consumer.get_last_timestamp() == checkpoint + window
        assert consumer.get_recent_pushed_events() == []
        # the backlog is collected without waiting
        clock.sleep.assert_not_called()

        # 2nd window: empty, the checkpoint still moves forward
        mock_requests.get(URL, status_code=200, json={"logs": []})
        consumer.next_batch()

        assert mock_requests.last_request.qs["start"] == [unixtime_to_iso8601(checkpoint + window).lower()]
        assert consumer.get_last_timestamp() == checkpoint + 2 * window
        clock.sleep.assert_not_called()

        # 3rd window: its events were all already pushed (boundary second), the checkpoint still moves forward
        boundary_log = build_log("mail-2", checkpoint + 2 * window)
        with trigger.context as cache:
            cache["accepted_traffic"]["recent_pushed_events"] = [TrendMicroWorker.get_event_metadata(boundary_log)]
        mock_requests.get(URL, status_code=200, json={"logs": [boundary_log]})
        consumer.next_batch()

        assert consumer.get_last_timestamp() == checkpoint + 3 * window
        clock.sleep.assert_not_called()

        # last window: it reaches the collection limit, the connector then waits for the next batch
        mock_requests.get(URL, status_code=200, json={"logs": []})
        consumer.next_batch()

        assert mock_requests.last_request.qs["end"] == [unixtime_to_iso8601(collection_limit).lower()]
        assert consumer.get_last_timestamp() == collection_limit
        clock.sleep.assert_called_once_with(consumer.frequency)

    assert pushed_mail_ids(trigger) == ["mail-1"]


def test_quiet_tenant_polls_a_constant_window(trigger, clock):
    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    previous_checkpoint = NOW - DELAY - 5 * 60  # default lower bound of the first window
    for elapsed in (0, 600, 1200):
        clock.now = NOW + elapsed
        with requests_mock.Mocker() as mock_requests:
            mock_requests.get(URL, status_code=200, content=b"")
            consumer.next_batch()

            # without events, the window still moves forward instead of growing up to the 72-hour limit
            assert mock_requests.last_request.qs["start"] == [unixtime_to_iso8601(previous_checkpoint).lower()]

        assert consumer.get_last_timestamp() == NOW + elapsed - DELAY
        previous_checkpoint = NOW + elapsed - DELAY

    assert trigger.push_events_to_intakes.call_count == 0


def test_no_request_while_the_checkpoint_is_at_the_collection_limit(trigger, clock):
    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(NOW - DELAY)

    with requests_mock.Mocker() as mock_requests:
        consumer.next_batch()

        assert mock_requests.call_count == 0

    assert consumer.get_last_timestamp() == NOW - DELAY
    clock.sleep.assert_called_once_with(consumer.frequency)


def test_failed_window_waits_for_the_next_batch_even_when_catching_up(trigger, clock):
    checkpoint = NOW - 3 * 3600

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, **PAGE_ERROR)
        consumer.next_batch()

    assert consumer.get_last_timestamp() == checkpoint
    clock.sleep.assert_called_once_with(consumer.frequency)


@pytest.mark.parametrize("failure", ["request_exception", "push_failure"])
def test_retry_cache_survives_an_exception_during_the_window(trigger, paginated_responses, failure):
    checkpoint, window_end, pages = paginated_responses

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    with requests_mock.Mocker() as mock_requests:
        if failure == "request_exception":
            # the second page times out: the exception escapes next_batch, as it would in run()
            mock_requests.get(URL, [{"status_code": 200, "json": pages[0]}, {"exc": requests.exceptions.ReadTimeout}])
            expected_error: type[Exception] = requests.exceptions.ReadTimeout
        else:
            # the intake rejects the second page
            mock_requests.get(URL, [{"status_code": 200, "json": page} for page in pages])
            trigger.push_events_to_intakes.side_effect = [None, RuntimeError("intake unavailable")]
            expected_error = RuntimeError

        with pytest.raises(expected_error):
            consumer.next_batch()

    assert consumer.get_last_timestamp() == checkpoint
    assert sorted(metadata["mailID"] for _, metadata in consumer.incomplete_window_events) == ["mail-1", "mail-2"]

    # the retry doesn't push the first page again
    trigger.push_events_to_intakes.reset_mock(side_effect=True)
    with requests_mock.Mocker() as mock_requests:
        mock_requests.get(URL, [{"status_code": 200, "json": page} for page in pages])
        consumer.next_batch()

    assert pushed_mail_ids(trigger) == ["mail-3", "mail-4", "mail-5", "mail-6"]
    assert consumer.get_last_timestamp() == window_end
    assert consumer.incomplete_window_events == []
