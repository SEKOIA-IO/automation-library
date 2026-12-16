from unittest.mock import Mock, patch

import aiohttp
import pytest

from office365.management_api.errors import (
    FailedToGetO365AuditContent,
    FailedToGetO365SubscriptionContents,
    FailedToListO365Subscriptions,
)
from office365.management_api.retry import is_transient_error, log_retry, wait_retry


def caused_by(error: Exception, cause: BaseException) -> Exception:
    error.__cause__ = cause
    return error


@pytest.mark.parametrize(
    "error,expected",
    [
        pytest.param(FailedToGetO365AuditContent(status_code=429), True, id="throttling"),
        pytest.param(FailedToGetO365AuditContent(status_code=504), True, id="gateway_timeout"),
        pytest.param(FailedToGetO365AuditContent(status_code=400), False, id="client_error"),
        pytest.param(FailedToGetO365AuditContent(status_code=403), False, id="permission_error"),
        pytest.param(aiohttp.ClientConnectionError("connection reset"), True, id="connection_error"),
        pytest.param(TimeoutError(), True, id="timeout"),
        pytest.param(aiohttp.ServerDisconnectedError(), True, id="server_disconnected"),
        pytest.param(aiohttp.ClientPayloadError("payload is not completed"), True, id="truncated_body"),
        pytest.param(TimeoutError(), True, id="timeout"),
        pytest.param(aiohttp.InvalidURL("not a url"), False, id="invalid_url"),
        pytest.param(aiohttp.ContentTypeError(Mock(), ()), False, id="content_type_error"),
        pytest.param(FailedToListO365Subscriptions(status_code=504), True, id="list_subscriptions"),
        pytest.param(FailedToGetO365SubscriptionContents(status_code=503), True, id="subscription_contents"),
        pytest.param(FailedToGetO365SubscriptionContents(status_code=401), False, id="subscription_contents_401"),
        pytest.param(
            caused_by(FailedToListO365Subscriptions(error_message="reset"), aiohttp.ClientOSError()),
            True,
            id="wrapped_transport_error",
        ),
        pytest.param(
            caused_by(FailedToListO365Subscriptions(error_message="bad json"), ValueError("bad json")),
            False,
            id="wrapped_invalid_json",
        ),
        pytest.param(FailedToListO365Subscriptions(error_code="AF10001"), False, id="business_error"),
        pytest.param(ValueError("unexpected"), False, id="unexpected_error"),
    ],
)
def test_is_transient_error(error, expected):
    assert is_transient_error(error) is expected


async def get_content():
    """A read call of the client, as wrapped by tenacity"""


def retry_state(error: BaseException | None, attempt_number: int = 1, fn=get_content) -> Mock:
    state = Mock(attempt_number=attempt_number, fn=fn)
    state.outcome = Mock(exception=Mock(return_value=error)) if error else None
    return state


@pytest.mark.parametrize(
    "error,attempt_number,expected_wait",
    [
        pytest.param(FailedToGetO365AuditContent(status_code=429, retry_after="30"), 1, 30.0, id="retry_after"),
        pytest.param(FailedToGetO365AuditContent(status_code=429, retry_after="3600"), 1, 120.0, id="capped"),
        pytest.param(FailedToGetO365AuditContent(status_code=429, retry_after="-5"), 1, 0.0, id="negative"),
        pytest.param(FailedToGetO365AuditContent(status_code=503, retry_after="soon"), 2, 4, id="invalid_value"),
        pytest.param(FailedToGetO365AuditContent(status_code=504), 3, 8, id="exponential_backoff"),
        pytest.param(TimeoutError(), 10, 60, id="backoff_is_capped"),
        pytest.param(None, 1, 2, id="no_outcome"),
    ],
)
def test_wait_retry(error, attempt_number, expected_wait):
    assert wait_retry(retry_state(error, attempt_number)) == expected_wait


@pytest.mark.parametrize(
    "error,fn,expected_call,expected_status_code,expected_error",
    [
        pytest.param(
            FailedToGetO365AuditContent(status_code=504),
            get_content,
            "get_content",
            504,
            "FailedToGetO365AuditContent",
            id="http",
        ),
        pytest.param(TimeoutError(), get_content, "get_content", None, "TimeoutError", id="transport"),
        pytest.param(None, None, None, None, None, id="no_outcome"),
    ],
)
def test_log_retry(error, fn, expected_call, expected_status_code, expected_error):
    with patch("office365.management_api.retry.logger") as logger:
        log_retry(retry_state(error, attempt_number=2, fn=fn))

    logger.warning.assert_called_once_with(
        "Transient error from the Office 365 Management API, retrying",
        call=expected_call,
        attempt=2,
        status_code=expected_status_code,
        error=expected_error,
    )
