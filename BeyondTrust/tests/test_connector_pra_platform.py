from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest
import requests_mock

from beyondtrust_modules import BeyondTrustModule
from beyondtrust_modules.connector_pra_platform import (
    BeyondTrustPRAPlatformConfiguration,
    BeyondTrustPRAPlatformConnector,
)
from beyondtrust_modules.models import BeyondTrustModuleConfiguration

from .expectations import EXPECTED_SESSION_EVENTS


@pytest.fixture
def trigger(data_storage):
    module = BeyondTrustModule()
    module.configuration = cast(
        Any,
        BeyondTrustModuleConfiguration(
            base_url="https://tenant.beyondtrustcloud.com",
            client_id="client_1",
            client_secret="SECRET",
        ).model_dump(),
    )
    trigger = BeyondTrustPRAPlatformConnector(module=module, data_path=data_storage)
    trigger.log = MagicMock()
    trigger.log_exception = MagicMock()
    trigger.push_events_to_intakes = MagicMock()
    trigger.configuration = cast(
        Any,
        BeyondTrustPRAPlatformConfiguration(
            intake_key="intake_key",
            frequency=300,
        ).model_dump(),
    )
    yield trigger


def test_fetch_events(trigger, sessions_list_xml_with_one, session_xml):
    with requests_mock.Mocker() as mock_requests:
        mock_requests.register_uri(
            "POST",
            f"https://tenant.beyondtrustcloud.com/oauth2/token",
            json={
                "access_token": "foo-token",
                "token_type": "bearer",
                "expires_in": 1799,
            },
        )

        mock_requests.register_uri(
            "POST",
            "https://tenant.beyondtrustcloud.com/api/reporting",
            [{"content": sessions_list_xml_with_one}, {"content": session_xml}],
        )

        trigger.from_date = 1732810704
        events = trigger.fetch_events()

        assert list(events) == [EXPECTED_SESSION_EVENTS]

        assert trigger.from_date == 1733240467
        assert trigger.sessions_cache["e9e99aeb9ad54fb381634498502c5a1b"] == 1


def test_next_batch_sleep_until_next_round(trigger, sessions_list_xml_with_one, session_xml):
    with patch("beyondtrust_modules.connector_base.time") as mock_time, requests_mock.Mocker() as mock_requests:
        mock_requests.register_uri(
            "POST",
            f"https://tenant.beyondtrustcloud.com/oauth2/token",
            json={
                "access_token": "foo-token",
                "token_type": "bearer",
                "expires_in": 1799,
            },
        )

        mock_requests.register_uri(
            "POST",
            "https://tenant.beyondtrustcloud.com/api/reporting",
            [{"content": sessions_list_xml_with_one}, {"content": session_xml}],
        )

        batch_duration = 16  # the batch lasts 16 seconds
        start_time = 1666711174.0
        end_time = start_time + batch_duration
        mock_time.time.side_effect = [start_time, end_time]

        trigger.next_batch()

        assert trigger.push_events_to_intakes.call_count == 1
        assert mock_time.sleep.call_count == 1


def test_fetch_events_face_error(trigger, sessions_list_xml_with_one, session_xml):
    with requests_mock.Mocker() as mock_requests:
        mock_requests.register_uri(
            "POST",
            f"https://tenant.beyondtrustcloud.com/oauth2/token",
            json={
                "access_token": "foo-token",
                "token_type": "bearer",
                "expires_in": 1799,
            },
        )

        mock_requests.register_uri(
            "POST",
            "https://tenant.beyondtrustcloud.com/api/reporting",
            status_code=500,
            json={"error": "Internal Server Error"},
        )

        trigger.from_date = 1732810704
        events = trigger.fetch_events()

        assert list(events) == []


def test_fetch_events_xml_error_with_attributes(trigger, error_response_xml):
    """Test that error responses containing <error> tags with XML attributes are properly detected and logged."""
    with requests_mock.Mocker() as mock_requests:
        mock_requests.register_uri(
            "POST",
            f"https://tenant.beyondtrustcloud.com/oauth2/token",
            json={
                "access_token": "foo-token",
                "token_type": "bearer",
                "expires_in": 1799,
            },
        )

        mock_requests.register_uri(
            "POST",
            "https://tenant.beyondtrustcloud.com/api/reporting",
            status_code=200,
            content=error_response_xml,
        )

        trigger.from_date = 1732810704
        events = trigger.fetch_events()

        assert list(events) == []
        # Verify that the error was logged with the expected format
        expected_error_msg = f"An error occurred. response: {error_response_xml.decode('utf-8')}"
        trigger.log.assert_any_call(expected_error_msg, level="error")


def test_fetch_events_no_data_error_message_is_not_logged_as_error(trigger):
    no_data_error_xml = b"""<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<error xmlns=\"http://www.beyondtrust.com/sra/namespaces/API/reporting\">No Support report information matching your chosen criteria is available.</error>"""

    with requests_mock.Mocker() as mock_requests:
        mock_requests.register_uri(
            "POST",
            "https://tenant.beyondtrustcloud.com/oauth2/token",
            json={"access_token": "foo-token", "token_type": "bearer", "expires_in": 1799},
        )
        mock_requests.register_uri(
            "POST",
            "https://tenant.beyondtrustcloud.com/api/reporting",
            [{"content": no_data_error_xml}],
        )

        assert list(trigger.fetch_events()) == []
        assert not any(call.kwargs.get("level") == "error" for call in trigger.log.call_args_list)


def test_load_cache_and_skip_cached_session(trigger):
    with trigger.cursor._context as cache:
        cache["sessions_cache"] = ["cached-session-id"]

    loaded = trigger.load_sessions_cache()
    assert "cached-session-id" in loaded
    trigger.sessions_cache = loaded

    session_listing = b"""<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<session_summary_list xmlns=\"http://www.beyondtrust.com/sra/namespaces/API/reporting\">
<session_summary lsid=\"cached-session-id\" has_recording=\"0\"/>
</session_summary_list>"""

    with requests_mock.Mocker() as mock_requests:
        mock_requests.register_uri(
            "POST",
            "https://tenant.beyondtrustcloud.com/oauth2/token",
            json={"access_token": "foo-token", "token_type": "bearer", "expires_in": 1799},
        )
        mock_requests.register_uri(
            "POST",
            "https://tenant.beyondtrustcloud.com/api/reporting",
            [{"content": session_listing}],
        )

        assert list(trigger.fetch_events()) == []


def test_return_on_get_session_error(trigger):
    session_listing = b"""<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<session_summary_list xmlns=\"http://www.beyondtrust.com/sra/namespaces/API/reporting\">
<session_summary lsid=\"new-session-id\" has_recording=\"0\"/>
</session_summary_list>"""

    with requests_mock.Mocker() as mock_requests:
        mock_requests.register_uri(
            "POST",
            "https://tenant.beyondtrustcloud.com/oauth2/token",
            json={"access_token": "foo-token", "token_type": "bearer", "expires_in": 1799},
        )
        mock_requests.register_uri(
            "POST",
            "https://tenant.beyondtrustcloud.com/api/reporting",
            [{"content": session_listing}, {"status_code": 500, "json": {"message": "boom"}}],
        )

        assert list(trigger.fetch_events()) == []


SESSION_LISTING_TWO = b"""<?xml version="1.0" encoding="UTF-8"?>
<session_summary_list xmlns="http://www.beyondtrust.com/sra/namespaces/API/reporting">
<session_summary lsid="failing-session-id" has_recording="0"/>
<session_summary lsid="e9e99aeb9ad54fb381634498502c5a1b" has_recording="0"/>
</session_summary_list>"""


def _mock_reporting(mock_requests, responses):
    mock_requests.register_uri(
        "POST",
        "https://tenant.beyondtrustcloud.com/oauth2/token",
        json={"access_token": "foo-token", "token_type": "bearer", "expires_in": 1799},
    )
    mock_requests.register_uri("POST", "https://tenant.beyondtrustcloud.com/api/reporting", responses)


def test_fetch_events_session_without_jump_group_name(trigger, sessions_list_xml_with_one):
    session = b"""<?xml version="1.0" encoding="UTF-8"?>
<session_list xmlns="http://www.beyondtrust.com/sra/namespaces/API/reporting">
<session lsid="e9e99aeb9ad54fb381634498502c5a1b">
    <end_time timestamp="1733240467">2024-12-03T15:41:07+00:00</end_time>
    <jump_group type="shared" />
    <session_details><event timestamp="1733240000" event_type="Evt" /></session_details>
</session>
</session_list>"""

    with requests_mock.Mocker() as mock_requests:
        _mock_reporting(mock_requests, [{"content": sessions_list_xml_with_one}, {"content": session}])

        trigger.from_date = 1732810704
        events = list(trigger.fetch_events())

    assert events == [
        [
            {
                "timestamp": "1733240000",
                "event_type": "Evt",
                "session_id": "e9e99aeb9ad54fb381634498502c5a1b",
                "jump_group": {"type": "shared"},
            }
        ]
    ]
    assert trigger.from_date == 1733240467


INVALID_SESSION_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<session_list xmlns="http://www.beyondtrust.com/sra/namespaces/API/reporting">
<session><session_details /></session>
</session_list>"""


@pytest.mark.parametrize("failing_details", ["invalid_session", "xml_error"])
def test_fetch_events_failing_session_does_not_block_the_others(
    trigger, session_xml, error_response_xml, failing_details
):
    failing_content = INVALID_SESSION_XML if failing_details == "invalid_session" else error_response_xml

    with requests_mock.Mocker() as mock_requests:
        _mock_reporting(
            mock_requests,
            [{"content": SESSION_LISTING_TWO}, {"content": failing_content}, {"content": session_xml}],
        )

        trigger.from_date = 1732810704
        events = list(trigger.fetch_events())

    assert events == [EXPECTED_SESSION_EVENTS]
    # the failing session is not remembered as collected but scheduled for a retry
    assert "failing-session-id" not in trigger.sessions_cache
    assert trigger.load_sessions_to_retry() == {"failing-session-id": 1}
    assert "e9e99aeb9ad54fb381634498502c5a1b" in trigger.load_sessions_cache()
    # the checkpoint moves forward anyway
    assert trigger.from_date == 1733240467


def test_fetch_events_retries_failed_session_even_if_no_longer_listed(trigger, session_xml, error_response_xml):
    with trigger.cursor._context as cache:
        cache["sessions_to_retry"] = {"e9e99aeb9ad54fb381634498502c5a1b": 1}

    empty_listing = b"""<?xml version="1.0" encoding="UTF-8"?>
<session_summary_list xmlns="http://www.beyondtrust.com/sra/namespaces/API/reporting">
</session_summary_list>"""

    with requests_mock.Mocker() as mock_requests:
        _mock_reporting(mock_requests, [{"content": empty_listing}, {"content": session_xml}])

        trigger.from_date = 1732810704
        events = list(trigger.fetch_events())

    assert events == [EXPECTED_SESSION_EVENTS]
    assert trigger.load_sessions_to_retry() == {}
    assert "e9e99aeb9ad54fb381634498502c5a1b" in trigger.load_sessions_cache()


def test_fetch_events_gives_up_on_session_after_max_attempts(trigger, sessions_list_xml_with_one, error_response_xml):
    with trigger.cursor._context as cache:
        cache["sessions_to_retry"] = {"e9e99aeb9ad54fb381634498502c5a1b": trigger.MAX_SESSION_ATTEMPTS - 1}

    with requests_mock.Mocker() as mock_requests:
        _mock_reporting(mock_requests, [{"content": sessions_list_xml_with_one}, {"content": error_response_xml}])

        trigger.from_date = 1732810704
        assert list(trigger.fetch_events()) == []

    assert trigger.load_sessions_to_retry() == {}
    trigger.log.assert_any_call(
        message=f"Giving up on the session e9e99aeb9ad54fb381634498502c5a1b after {trigger.MAX_SESSION_ATTEMPTS} failed attempts",
        level="error",
    )
    # the abandoned session is not fetched again while it remains listed
    assert "e9e99aeb9ad54fb381634498502c5a1b" in trigger.load_sessions_cache()


def test_session_is_not_remembered_when_forwarding_fails(trigger, sessions_list_xml_with_one, session_xml):
    trigger.push_events_to_intakes.side_effect = Exception("intake unavailable")

    with requests_mock.Mocker() as mock_requests:
        _mock_reporting(mock_requests, [{"content": sessions_list_xml_with_one}, {"content": session_xml}])

        trigger.from_date = 1732810704
        with pytest.raises(Exception, match="intake unavailable"):
            trigger.next_batch()

    assert "e9e99aeb9ad54fb381634498502c5a1b" not in trigger.sessions_cache
    assert "e9e99aeb9ad54fb381634498502c5a1b" not in trigger.load_sessions_cache()
    assert trigger.from_date == 1732810704


def test_fetch_events_retries_failed_session_on_no_data_listing(trigger, session_xml):
    with trigger.cursor._context as cache:
        cache["sessions_to_retry"] = {"e9e99aeb9ad54fb381634498502c5a1b": 1}

    no_data_error_xml = b"""<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<error xmlns=\"http://www.beyondtrust.com/sra/namespaces/API/reporting\">No Support report information matching your chosen criteria is available.</error>"""

    with requests_mock.Mocker() as mock_requests:
        _mock_reporting(mock_requests, [{"content": no_data_error_xml}, {"content": session_xml}])

        trigger.from_date = 1732810704
        events = list(trigger.fetch_events())

    assert events == [EXPECTED_SESSION_EVENTS]
    assert trigger.load_sessions_to_retry() == {}


def test_retried_session_is_kept_for_retry_when_forwarding_fails(trigger, session_xml):
    with trigger.cursor._context as cache:
        cache["sessions_to_retry"] = {"e9e99aeb9ad54fb381634498502c5a1b": 1}
    trigger.push_events_to_intakes.side_effect = Exception("intake unavailable")

    empty_listing = b"""<?xml version="1.0" encoding="UTF-8"?>
<session_summary_list xmlns="http://www.beyondtrust.com/sra/namespaces/API/reporting">
</session_summary_list>"""

    with requests_mock.Mocker() as mock_requests:
        _mock_reporting(mock_requests, [{"content": empty_listing}, {"content": session_xml}])

        trigger.from_date = 1732810704
        with pytest.raises(Exception, match="intake unavailable"):
            trigger.next_batch()

    assert trigger.load_sessions_to_retry() == {"e9e99aeb9ad54fb381634498502c5a1b": 1}
    assert "e9e99aeb9ad54fb381634498502c5a1b" not in trigger.load_sessions_cache()


@pytest.mark.parametrize(
    "status_code,expected_events,expected_retry",
    [
        # session-specific error: counted, the other sessions are still collected
        (404, [EXPECTED_SESSION_EVENTS], {"failing-session-id": 1}),
        # the API may be unavailable: counted, the poll stops
        (500, [], {"failing-session-id": 1}),
        # authentication or rate limit issue: not counted, the poll stops
        (401, [], {}),
        (429, [], {}),
    ],
)
def test_fetch_events_http_error_on_session_details(
    trigger, session_xml, status_code, expected_events, expected_retry
):
    with requests_mock.Mocker() as mock_requests:
        _mock_reporting(
            mock_requests,
            [
                {"content": SESSION_LISTING_TWO},
                {"status_code": status_code, "json": {"message": "boom"}},
                {"content": session_xml},
            ],
        )

        trigger.from_date = 1732810704
        events = list(trigger.fetch_events())

    assert events == expected_events
    assert trigger.load_sessions_to_retry() == expected_retry
