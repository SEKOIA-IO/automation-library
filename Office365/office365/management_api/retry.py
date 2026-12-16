import functools
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp
from tenacity import RetryCallState, retry, retry_if_exception, stop_after_attempt, wait_exponential

from .constants import OFFICE365_RETRY_AFTER_MAX_SECONDS, OFFICE365_RETRYABLE_STATUS_CODES
from .errors import (
    ContextualizedO365Exception,
    FailedToGetO365AuditContent,
    FailedToGetO365SubscriptionContents,
    FailedToListO365Subscriptions,
)
from .logging import get_logger

logger = get_logger()

_exponential_wait = wait_exponential(multiplier=2, max=60)

# Transport errors worth retrying: lost or refused connections (server timeouts included), truncated bodies, timeouts.
# Other `aiohttp.ClientError` (e.g. `InvalidURL`, `ContentTypeError`) would fail again the same way.
TRANSIENT_TRANSPORT_ERRORS = (aiohttp.ClientConnectionError, aiohttp.ClientPayloadError, TimeoutError)

# Errors raised by the read calls of the client, with the HTTP status in their context
_READ_CALL_ERRORS = (FailedToListO365Subscriptions, FailedToGetO365SubscriptionContents, FailedToGetO365AuditContent)


def is_transient_error(error: BaseException) -> bool:
    """Tell if a read call to the Office 365 Management API failed on a transient error (HTTP or transport)"""
    if isinstance(error, TRANSIENT_TRANSPORT_ERRORS):
        return True

    if isinstance(error, _READ_CALL_ERRORS):
        return error.context.get("status_code") in OFFICE365_RETRYABLE_STATUS_CODES or isinstance(
            error.__cause__, TRANSIENT_TRANSPORT_ERRORS
        )

    return False


def wait_retry(retry_state: RetryCallState) -> float:
    """Wait for the delay asked by the `Retry-After` header (capped), or back off exponentially"""
    error = retry_state.outcome.exception() if retry_state.outcome else None
    retry_after: str | None = getattr(error, "context", {}).get("retry_after")

    if retry_after is not None:
        try:
            return max(0.0, min(float(retry_after), OFFICE365_RETRY_AFTER_MAX_SECONDS))
        except ValueError:  # an HTTP-date instead of seconds
            pass

    return _exponential_wait(retry_state)


def log_retry(retry_state: RetryCallState) -> None:
    """Log a failed call to the Office 365 Management API before the next retry"""
    error = retry_state.outcome.exception() if retry_state.outcome else None
    logger.warning(
        "Transient error from the Office 365 Management API, retrying",
        call=retry_state.fn.__name__ if retry_state.fn else None,
        attempt=retry_state.attempt_number,
        status_code=getattr(error, "context", {}).get("status_code"),
        error=type(error).__name__ if error else None,
    )


# Retry a read call of the client on transient errors, honouring `Retry-After`
retry_on_transient_error = retry(
    retry=retry_if_exception(is_transient_error),
    wait=wait_retry,
    stop=stop_after_attempt(5),
    before_sleep=log_retry,
    reraise=True,
)


def reauthenticate_on_unauthorized[ResultT](
    func: Callable[..., Awaitable[ResultT]],
) -> Callable[..., Awaitable[ResultT]]:
    """Retry a call once with a new access token when Microsoft rejects the current one (HTTP 401)

    Microsoft can reject a token that is still valid on our side (e.g. revoked or rotated keys on their side):
    a single 401 must not restart the connector. A 401 that persists with a new token is raised.
    """

    @functools.wraps(func)
    async def wrapper(self: Any, *args: Any, **kwargs: Any) -> ResultT:
        try:
            return await func(self, *args, **kwargs)
        except ContextualizedO365Exception as error:
            if not error.is_unauthorized:
                raise

            logger.warning(
                "The Office 365 Management API rejected the access token, retrying with a new one",
                call=func.__name__,
            )
            self.reset_token()
            return await func(self, *args, **kwargs)

    return wrapper
