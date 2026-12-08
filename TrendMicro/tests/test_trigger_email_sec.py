import time
from unittest.mock import MagicMock, Mock, patch

import orjson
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


def test_saving_checkpoint(trigger):
    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")

    now = int(time.time())

    result = consumer.get_last_timestamp()
    assert now - result <= 5 * 60 + 5

    consumer.set_last_timestamp(last_timestamp=now)

    result = consumer.get_last_timestamp()
    assert result == now

    consumer.set_last_timestamp(last_timestamp=0)
    result = consumer.get_last_timestamp()
    assert result > 0


def test_fetch_event(trigger, response_message):
    with (
        requests_mock.Mocker() as mock_requests,
        patch(
            "trendmicro_modules.trigger_email_sec.TrendMicroWorker.get_last_timestamp",
            return_value=1666711174 - 60,
        ) as mock_get_ts,
        patch("trendmicro_modules.trigger_email_sec.TrendMicroWorker.set_last_timestamp") as mock_set_ts,
        patch("trendmicro_modules.trigger_email_sec.time") as mock_time,
    ):
        mock_requests.get(
            "https://api.tmes.trendmicro.eu/api/v1/log/mailtrackinglog",
            # the first page has a nextToken; the second one, without nextToken, ends the window
            [{"status_code": 200, "json": response_message}, {"status_code": 200, "json": {"logs": []}}],
        )

        batch_duration = 16  # the batch lasts 16 seconds
        start_time = 1666711174.0
        end_time = start_time + batch_duration
        mock_time.time.side_effect = [
            start_time,  # 1st batch start
            start_time,  # 1st iterate_through_pages
            start_time,  # 1st events lag measurement
            end_time,  # 1st batch end
            end_time,  # 2nd batch start
            end_time,  # 2nd iterate_through_pages
            end_time + batch_duration,  # 2nd batch start
        ]

        consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
        consumer.next_batch()
        mock_time.sleep.assert_called_once_with(44)
        consumer.next_batch()

        assert trigger.push_events_to_intakes.call_count == 1


def test_fetch_empty_content(trigger, response_message_empty):
    with (
        requests_mock.Mocker() as mock_requests,
        patch(
            "trendmicro_modules.trigger_email_sec.TrendMicroWorker.get_last_timestamp",
            return_value=1666711174 - 60,
        ) as mock_get_ts,
        patch("trendmicro_modules.trigger_email_sec.TrendMicroWorker.set_last_timestamp") as mock_set_ts,
        patch("trendmicro_modules.trigger_email_sec.time") as mock_time,
    ):
        mock_requests.get(
            "https://api.tmes.trendmicro.eu/api/v1/log/mailtrackinglog",
            [{"status_code": 204, "content": response_message_empty}],
        )

        batch_duration = 0
        start_time = 1666711174.0
        end_time = start_time + batch_duration
        mock_time.time.side_effect = [start_time, start_time, end_time]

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


@pytest.fixture
def paginated_responses():
    now = int(time.time())
    checkpoint = now - 200  # within the last LATE_EVENTS_DELAY: the checkpoint follows the events
    max_gen_time = checkpoint + 120
    # logs are deliberately not sorted by genTime: the most recent one is on the first page
    pages = [
        {
            "nextToken": "token%2Fpage2",
            "logs": [build_log("mail-1", checkpoint + 10), build_log("mail-2", max_gen_time)],
        },
        {
            "nextToken": "token%2Fpage3",
            "logs": [build_log("mail-3", checkpoint + 20), build_log("mail-4", checkpoint + 30)],
        },
        {
            "logs": [build_log("mail-5", max_gen_time), build_log("mail-6", checkpoint + 40)],
        },
    ]
    return checkpoint, max_gen_time, pages


def test_fetch_all_pages(trigger, paginated_responses):
    checkpoint, max_gen_time, pages = paginated_responses
    url = "https://api.tmes.trendmicro.eu/api/v1/log/mailtrackinglog"

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    with requests_mock.Mocker() as mock_requests, patch("trendmicro_modules.trigger_email_sec.time.sleep"):
        mock_requests.get(url, [{"status_code": 200, "json": page} for page in pages])
        consumer.next_batch()

        # all the pages were requested, following the nextToken
        assert mock_requests.call_count == 3
        assert "token" not in mock_requests.request_history[0].qs
        assert mock_requests.request_history[1].qs["token"] == ["token/page2"]
        assert mock_requests.request_history[2].qs["token"] == ["token/page3"]

    pushed = [
        orjson.loads(event)["mailID"]
        for call in trigger.push_events_to_intakes.call_args_list
        for event in call.kwargs["events"]
    ]
    assert trigger.push_events_to_intakes.call_count == 3
    assert sorted(pushed) == ["mail-1", "mail-2", "mail-3", "mail-4", "mail-5", "mail-6"]

    # the checkpoint is the most recent genTime over all the pages
    assert consumer.get_last_timestamp() == max_gen_time
    # only the events at the checkpoint second are remembered
    assert sorted(event["mailID"] for event in consumer.get_recent_pushed_events()) == ["mail-2", "mail-5"]

    # the next run queries from the checkpoint, inclusive: the events of this second are returned again
    trigger.push_events_to_intakes.reset_mock()
    next_page = {"logs": [build_log("mail-5", max_gen_time), build_log("mail-2", max_gen_time)]}
    with requests_mock.Mocker() as mock_requests, patch("trendmicro_modules.trigger_email_sec.time.sleep"):
        mock_requests.get(url, status_code=200, json=next_page)
        consumer.next_batch()

        assert mock_requests.last_request.qs["start"] == [unixtime_to_iso8601(max_gen_time).lower()]

    # they are not pushed again
    assert trigger.push_events_to_intakes.call_count == 0
    assert consumer.get_last_timestamp() == max_gen_time

    # a new event in the same second is pushed, without duplicating the previous ones
    next_page["logs"].append(build_log("mail-7", max_gen_time))
    with requests_mock.Mocker() as mock_requests, patch("trendmicro_modules.trigger_email_sec.time.sleep"):
        mock_requests.get(url, status_code=200, json=next_page)
        consumer.next_batch()

    assert trigger.push_events_to_intakes.call_count == 1
    assert [orjson.loads(event)["mailID"] for event in trigger.push_events_to_intakes.call_args.kwargs["events"]] == [
        "mail-7"
    ]
    assert consumer.get_last_timestamp() == max_gen_time
    assert sorted(event["mailID"] for event in consumer.get_recent_pushed_events()) == ["mail-2", "mail-5", "mail-7"]


def test_checkpoint_not_moved_when_a_page_fails(trigger, paginated_responses):
    checkpoint, _max_gen_time, pages = paginated_responses
    url = "https://api.tmes.trendmicro.eu/api/v1/log/mailtrackinglog"

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    with requests_mock.Mocker() as mock_requests, patch("trendmicro_modules.trigger_email_sec.time.sleep"):
        mock_requests.get(
            url,
            [{"status_code": 200, "json": pages[0]}, {"status_code": 500, "text": "Internal Server Error"}],
        )
        consumer.next_batch()

    assert trigger.push_events_to_intakes.call_count == 1
    # the second page was not collected: the window must be collected again on the next run
    assert consumer.get_last_timestamp() == checkpoint
    assert consumer.get_recent_pushed_events() == []


def test_first_window_is_retried_from_the_same_start_when_a_page_fails(trigger):
    url = "https://api.tmes.trendmicro.eu/api/v1/log/mailtrackinglog"
    now = 1793016000
    first_start = now - 5 * 60
    first_page = {"nextToken": "token%2Fpage2", "logs": [build_log("mail-1", first_start + 200)]}

    # no checkpoint yet: the first window starts 5 minutes ago and its second page fails
    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    with (
        requests_mock.Mocker() as mock_requests,
        patch("trendmicro_modules.trigger_email_sec.time.time", return_value=now),
        patch("trendmicro_modules.trigger_email_sec.time.sleep"),
    ):
        mock_requests.get(
            url,
            [{"status_code": 200, "json": first_page}, {"status_code": 500, "text": "Internal Server Error"}],
        )
        consumer.next_batch()

        # the clock stays patched: the real one would apply the 72-hour retention limit to the checkpoint
        assert mock_requests.request_history[0].qs["start"] == [unixtime_to_iso8601(first_start).lower()]
        assert consumer.get_last_timestamp() == first_start

    # two minutes later, the retry must start from the same lower bound, not from a new "5 minutes ago"
    with (
        requests_mock.Mocker() as mock_requests,
        patch("trendmicro_modules.trigger_email_sec.time.time", return_value=now + 120),
        patch("trendmicro_modules.trigger_email_sec.time.sleep"),
    ):
        mock_requests.get(url, status_code=200, json={"logs": [build_log("mail-1", first_start + 200)]})
        consumer.next_batch()

        assert mock_requests.request_history[0].qs["start"] == [unixtime_to_iso8601(first_start).lower()]
        assert consumer.get_last_timestamp() == first_start + 200


def test_empty_page_with_next_token_does_not_end_the_window(trigger):
    url = "https://api.tmes.trendmicro.eu/api/v1/log/mailtrackinglog"
    checkpoint = int(time.time()) - 200
    pages = [
        {"nextToken": "token%2Fpage2", "logs": [build_log("mail-1", checkpoint + 100)]},
        {"nextToken": "token%2Fpage3", "logs": []},
        {"logs": [build_log("mail-2", checkpoint + 10)]},
    ]

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    with requests_mock.Mocker() as mock_requests, patch("trendmicro_modules.trigger_email_sec.time.sleep"):
        mock_requests.get(url, [{"status_code": 200, "json": page} for page in pages])
        consumer.next_batch()

    assert mock_requests.call_count == 3
    pushed = [
        orjson.loads(event)["mailID"]
        for call in trigger.push_events_to_intakes.call_args_list
        for event in call.kwargs["events"]
    ]
    assert pushed == ["mail-1", "mail-2"]
    assert consumer.get_last_timestamp() == checkpoint + 100


def test_logs_of_the_same_mail_are_not_deduplicated(trigger):
    url = "https://api.tmes.trendmicro.eu/api/v1/log/mailtrackinglog"
    checkpoint = int(time.time()) - 200
    deferred_first = build_log("mail-1", checkpoint + 10) | {"action": "Deferred"}
    deferred_again = build_log("mail-1", checkpoint + 70) | {"action": "Deferred"}
    other_recipient = build_log("mail-1", checkpoint + 70) | {"action": "Deferred", "recipient": "other@example.com"}
    pages = [
        {"nextToken": "token%2Fpage2", "logs": [deferred_first, deferred_again]},
        {"logs": [other_recipient, deferred_again]},
    ]

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    with requests_mock.Mocker() as mock_requests, patch("trendmicro_modules.trigger_email_sec.time.sleep"):
        mock_requests.get(url, [{"status_code": 200, "json": page} for page in pages])
        consumer.next_batch()

    pushed = [
        orjson.loads(event)
        for call in trigger.push_events_to_intakes.call_args_list
        for event in call.kwargs["events"]
    ]
    # the three distinct logs are pushed, the true duplicate of the second page is skipped
    assert pushed == [deferred_first, deferred_again, other_recipient]


def test_legacy_recent_pushed_events_do_not_drop_distinct_logs(trigger):
    url = "https://api.tmes.trendmicro.eu/api/v1/log/mailtrackinglog"
    checkpoint = int(time.time()) - 200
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

    with requests_mock.Mocker() as mock_requests, patch("trendmicro_modules.trigger_email_sec.time.sleep"):
        mock_requests.get(url, status_code=200, json={"logs": [boundary_log, later_deferral, other_recipient]})
        consumer.next_batch()

    pushed = [
        orjson.loads(event)
        for call in trigger.push_events_to_intakes.call_args_list
        for event in call.kwargs["events"]
    ]
    # the logs sharing the legacy key are not dropped; the boundary log is pushed again once
    assert pushed == [boundary_log, later_deferral, other_recipient]
    assert consumer.get_last_timestamp() == checkpoint + 60
    assert consumer.get_recent_pushed_events() == [
        TrendMicroWorker.get_event_metadata(later_deferral),
        TrendMicroWorker.get_event_metadata(other_recipient),
    ]


def pushed_mail_ids(trigger) -> list[str]:
    return [
        orjson.loads(event)["mailID"]
        for call in trigger.push_events_to_intakes.call_args_list
        for event in call.kwargs["events"]
    ]


def test_retries_of_an_incomplete_window_do_not_push_the_same_pages_again(trigger, paginated_responses):
    checkpoint, max_gen_time, pages = paginated_responses
    url = "https://api.tmes.trendmicro.eu/api/v1/log/mailtrackinglog"
    page_error = {"status_code": 500, "text": "Internal Server Error"}

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    # the second page keeps failing: the first one is pushed only once over the retries
    for _ in range(3):
        with requests_mock.Mocker() as mock_requests, patch("trendmicro_modules.trigger_email_sec.time.sleep"):
            mock_requests.get(url, [{"status_code": 200, "json": pages[0]}, page_error])
            consumer.next_batch()

        assert mock_requests.call_count == 2
        assert consumer.get_last_timestamp() == checkpoint

    assert pushed_mail_ids(trigger) == ["mail-1", "mail-2"]
    trigger.log.assert_any_call(
        message="accepted_traffic: Failed to fetch the next page of events. The window will be retried",
        level="warning",
    )

    # the API recovers: only the remaining pages are pushed and the checkpoint covers the whole window
    with requests_mock.Mocker() as mock_requests, patch("trendmicro_modules.trigger_email_sec.time.sleep"):
        mock_requests.get(url, [{"status_code": 200, "json": page} for page in pages])
        consumer.next_batch()

    assert pushed_mail_ids(trigger) == ["mail-1", "mail-2", "mail-3", "mail-4", "mail-5", "mail-6"]
    assert consumer.get_last_timestamp() == max_gen_time
    assert sorted(event["mailID"] for event in consumer.get_recent_pushed_events()) == ["mail-2", "mail-5"]
    assert consumer.incomplete_window_events == []


def test_empty_body_behind_a_next_token_does_not_end_the_window(trigger, paginated_responses):
    checkpoint, max_gen_time, pages = paginated_responses
    url = "https://api.tmes.trendmicro.eu/api/v1/log/mailtrackinglog"

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    with requests_mock.Mocker() as mock_requests, patch("trendmicro_modules.trigger_email_sec.time.sleep"):
        mock_requests.get(url, [{"status_code": 200, "json": pages[0]}, {"status_code": 200, "content": b""}])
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
    with requests_mock.Mocker() as mock_requests, patch("trendmicro_modules.trigger_email_sec.time.sleep"):
        mock_requests.get(url, [{"status_code": 200, "json": page} for page in pages])
        consumer.next_batch()

    assert pushed_mail_ids(trigger) == ["mail-1", "mail-2", "mail-3", "mail-4", "mail-5", "mail-6"]
    assert consumer.get_last_timestamp() == max_gen_time


def test_first_page_error_does_not_mark_the_window_as_complete(trigger):
    url = "https://api.tmes.trendmicro.eu/api/v1/log/mailtrackinglog"
    checkpoint = int(time.time()) - 200

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    with (
        requests_mock.Mocker() as mock_requests,
        patch("trendmicro_modules.trigger_email_sec.time.sleep") as mock_sleep,
    ):
        mock_requests.get(url, status_code=500, text="Internal Server Error")
        consumer.next_batch()

    assert consumer.all_pages_fetched is False
    assert trigger.push_events_to_intakes.call_count == 0
    assert consumer.get_last_timestamp() == checkpoint
    # the error isn't reported as "no events", and the next attempt only waits for the batch delay
    logged_messages = [call.kwargs["message"] for call in trigger.log.call_args_list]
    assert not any("No events to forward" in message for message in logged_messages)
    mock_sleep.assert_called_once()


def test_backlog_is_collected_over_bounded_windows(trigger):
    url = "https://api.tmes.trendmicro.eu/api/v1/log/mailtrackinglog"
    now = 1793016000
    checkpoint = now - 3 * 3300 - 600  # a backlog of almost 3 hours: three bounded windows, then a last one
    window = TrendMicroWorker.MAX_WINDOW_DURATION
    delay = TrendMicroWorker.LATE_EVENTS_DELAY

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    with (
        requests_mock.Mocker() as mock_requests,
        patch("trendmicro_modules.trigger_email_sec.time.time", return_value=now),
        patch("trendmicro_modules.trigger_email_sec.time.sleep") as mock_sleep,
    ):
        # 1st window: bounded to MAX_WINDOW_DURATION, with an event early in the window
        mock_requests.get(url, status_code=200, json={"logs": [build_log("mail-1", checkpoint + 60)]})
        consumer.next_batch()

        assert mock_requests.last_request.qs["start"] == [unixtime_to_iso8601(checkpoint).lower()]
        assert mock_requests.last_request.qs["end"] == [unixtime_to_iso8601(checkpoint + window).lower()]
        # the checkpoint is saved at the end of the window (minus the delay for late events), not at the event
        assert consumer.get_last_timestamp() == checkpoint + window - delay
        assert consumer.get_recent_pushed_events() == []
        # the backlog is collected without waiting
        mock_sleep.assert_not_called()

        # 2nd window: empty, the checkpoint still moves forward
        second_start = checkpoint + window - delay
        mock_requests.get(url, status_code=200, json={"logs": []})
        consumer.next_batch()

        assert mock_requests.last_request.qs["start"] == [unixtime_to_iso8601(second_start).lower()]
        assert consumer.get_last_timestamp() == second_start + window - delay
        mock_sleep.assert_not_called()

        # 3rd window: its events were all already pushed (boundary second), the checkpoint still moves forward
        third_start = second_start + window - delay
        with trigger.context as cache:
            cache["accepted_traffic"]["recent_pushed_events"] = [
                TrendMicroWorker.get_event_metadata(build_log("mail-2", third_start))
            ]
        mock_requests.get(url, status_code=200, json={"logs": [build_log("mail-2", third_start)]})
        consumer.next_batch()

        assert consumer.get_last_timestamp() == third_start + window - delay
        mock_sleep.assert_not_called()

        # last window: it reaches now, the backlog is drained and the connector waits for the next batch
        last_start = third_start + window - delay
        assert last_start + window > now
        mock_requests.get(url, status_code=200, json={"logs": []})
        consumer.next_batch()

        assert mock_requests.last_request.qs["end"] == [unixtime_to_iso8601(now).lower()]
        assert consumer.get_last_timestamp() == now - delay
        mock_sleep.assert_called_once_with(consumer.frequency)

    assert pushed_mail_ids(trigger) == ["mail-1"]


def test_quiet_tenant_polls_a_constant_window(trigger):
    url = "https://api.tmes.trendmicro.eu/api/v1/log/mailtrackinglog"
    now = 1793016000
    delay = TrendMicroWorker.LATE_EVENTS_DELAY

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    previous_checkpoint = now - delay  # default lower bound of the first window
    for elapsed in (0, 600, 1200):
        with (
            requests_mock.Mocker() as mock_requests,
            patch("trendmicro_modules.trigger_email_sec.time.time", return_value=now + elapsed),
            patch("trendmicro_modules.trigger_email_sec.time.sleep"),
        ):
            mock_requests.get(url, status_code=200, content=b"")
            consumer.next_batch()

            # without events, the window stays LATE_EVENTS_DELAY long instead of growing up to the 72h limit
            assert mock_requests.last_request.qs["start"] == [unixtime_to_iso8601(previous_checkpoint).lower()]
            assert consumer.get_last_timestamp() == now + elapsed - delay
            previous_checkpoint = now + elapsed - delay

    assert trigger.push_events_to_intakes.call_count == 0


def test_failed_window_waits_for_the_next_batch_even_when_catching_up(trigger):
    url = "https://api.tmes.trendmicro.eu/api/v1/log/mailtrackinglog"
    now = 1793016000
    checkpoint = now - 3 * 3600

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    with (
        requests_mock.Mocker() as mock_requests,
        patch("trendmicro_modules.trigger_email_sec.time.time", return_value=now),
        patch("trendmicro_modules.trigger_email_sec.time.sleep") as mock_sleep,
    ):
        mock_requests.get(url, status_code=500, text="Internal Server Error")
        consumer.next_batch()

        assert consumer.get_last_timestamp() == checkpoint
        mock_sleep.assert_called_once_with(consumer.frequency)


@pytest.mark.parametrize("failure", ["request_exception", "push_failure"])
def test_retry_cache_survives_an_exception_during_the_window(trigger, paginated_responses, failure):
    checkpoint, max_gen_time, pages = paginated_responses
    url = "https://api.tmes.trendmicro.eu/api/v1/log/mailtrackinglog"

    consumer = TrendMicroWorker(connector=trigger, log_type="accepted_traffic")
    consumer.set_last_timestamp(checkpoint)

    with requests_mock.Mocker() as mock_requests, patch("trendmicro_modules.trigger_email_sec.time.sleep"):
        if failure == "request_exception":
            # the second page times out: the exception escapes next_batch, as it would in run()
            mock_requests.get(url, [{"status_code": 200, "json": pages[0]}, {"exc": requests.exceptions.ReadTimeout}])
            expected_error: type[Exception] = requests.exceptions.ReadTimeout
        else:
            # the intake rejects the second page
            mock_requests.get(url, [{"status_code": 200, "json": page} for page in pages])
            trigger.push_events_to_intakes.side_effect = [None, RuntimeError("intake unavailable")]
            expected_error = RuntimeError

        with pytest.raises(expected_error):
            consumer.next_batch()

    assert consumer.get_last_timestamp() == checkpoint
    assert sorted(metadata["mailID"] for _, metadata in consumer.incomplete_window_events) == ["mail-1", "mail-2"]

    # the retry doesn't push the first page again
    trigger.push_events_to_intakes.reset_mock(side_effect=True)
    with requests_mock.Mocker() as mock_requests, patch("trendmicro_modules.trigger_email_sec.time.sleep"):
        mock_requests.get(url, [{"status_code": 200, "json": page} for page in pages])
        consumer.next_batch()

    assert pushed_mail_ids(trigger) == ["mail-3", "mail-4", "mail-5", "mail-6"]
    assert consumer.get_last_timestamp() == max_gen_time
    assert consumer.incomplete_window_events == []
