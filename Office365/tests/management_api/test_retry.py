from unittest.mock import Mock, patch

import aiohttp
import pytest

from office365.management_api.errors import FailedToGetO365AuditContent, FailedToListO365Subscriptions
from office365.management_api.retry import is_transient_content_error, log_content_retry, wait_content_retry


@pytest.mark.parametrize(
    "error,expected",
    [
        pytest.param(FailedToGetO365AuditContent(status_code=429), True, id="throttling"),
        pytest.param(FailedToGetO365AuditContent(status_code=504), True, id="gateway_timeout"),
        pytest.param(FailedToGetO365AuditContent(status_code=400), False, id="client_error"),
        pytest.param(FailedToGetO365AuditContent(status_code=403), False, id="permission_error"),
        pytest.param(aiohttp.ClientConnectionError("connection reset"), True, id="connection_error"),
        pytest.param(TimeoutError(), True, id="timeout"),
        pytest.param(FailedToListO365Subscriptions(status_code=504), False, id="other_call"),
        pytest.param(ValueError("unexpected"), False, id="unexpected_error"),
    ],
)
def test_is_transient_content_error(error, expected):
    assert is_transient_content_error(error) is expected


def retry_state(error: BaseException | None, attempt_number: int = 1) -> Mock:
    state = Mock(attempt_number=attempt_number)
    state.outcome = Mock(exception=Mock(return_value=error)) if error else None
    return state


@pytest.mark.parametrize(
    "error,attempt_number,expected_wait",
    [
        pytest.param(FailedToGetO365AuditContent(status_code=429, retry_after="30"), 1, 30.0, id="retry_after"),
        pytest.param(FailedToGetO365AuditContent(status_code=429, retry_after="3600"), 1, 120.0, id="capped"),
        pytest.param(FailedToGetO365AuditContent(status_code=503, retry_after="soon"), 2, 4, id="invalid_value"),
        pytest.param(FailedToGetO365AuditContent(status_code=504), 3, 8, id="exponential_backoff"),
        pytest.param(TimeoutError(), 10, 60, id="backoff_is_capped"),
        pytest.param(None, 1, 2, id="no_outcome"),
    ],
)
def test_wait_content_retry(error, attempt_number, expected_wait):
    assert wait_content_retry(retry_state(error, attempt_number)) == expected_wait


@pytest.mark.parametrize(
    "error,expected_status_code,expected_error",
    [
        pytest.param(FailedToGetO365AuditContent(status_code=504), 504, "FailedToGetO365AuditContent", id="http"),
        pytest.param(TimeoutError(), None, "TimeoutError", id="transport"),
        pytest.param(None, None, None, id="no_outcome"),
    ],
)
def test_log_content_retry(error, expected_status_code, expected_error):
    with patch("office365.management_api.retry.logger") as logger:
        log_content_retry(retry_state(error, attempt_number=2))

    logger.warning.assert_called_once_with(
        "Failed to get the audit content, retrying",
        attempt=2,
        status_code=expected_status_code,
        error=expected_error,
    )
