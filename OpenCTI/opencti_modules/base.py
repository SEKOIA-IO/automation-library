import json
import re
from collections.abc import Callable
from functools import cached_property
from typing import Any

import requests
from pycti import OpenCTIApiClient
from sekoia_automation.action import Action

from opencti_modules import OpenCTIModule
from opencti_modules.client import build_client
from opencti_modules.errors import ArgumentError, ConfigurationError, OpenCTIHTTPError
from opencti_modules.filters import build_filter_group
from opencti_modules.pagination import paginate

AUTH_ERRORS = {"AUTH_REQUIRED", "AUTH_FAILURE"}
FORBIDDEN_ERRORS = {"FORBIDDEN_ACCESS"}
INCOMPATIBLE_ERROR_NAMES = {"GRAPHQL_VALIDATION_FAILED", "GRAPHQL_PARSE_FAILED"}
INCOMPATIBLE_ERROR_PATTERN = re.compile(
    r"Unknown argument|Cannot query field|Unknown type|Unknown enum value|Unknown field|is not defined by type"
)
MAX_HTTP_ERROR_LENGTH = 500


def _error_from_body(text: str) -> dict[str, Any] | None:
    """Parse a non-200 GraphQL body into the {name, error_message} dict pycti builds for HTTP 200 errors."""
    try:
        body = json.loads(text)
    except ValueError:
        return None
    if not isinstance(body, dict) or not isinstance(body.get("errors"), list) or not body["errors"]:
        return None
    error = body["errors"][0]
    if not isinstance(error, dict):
        return None
    extensions = error.get("extensions") or {}
    message = str(error.get("message", ""))
    return {"name": error.get("name") or extensions.get("code") or message, "error_message": message}


def _describe_graphql_error(error: dict[str, Any]) -> str:
    name = str(error.get("name", ""))
    message = str(error.get("error_message", ""))
    if name in INCOMPATIBLE_ERROR_NAMES or INCOMPATIBLE_ERROR_PATTERN.search(message):
        return (
            "Incompatible OpenCTI version: this integration requires OpenCTI 6.6 or later. "
            f"The server rejected the query: {message}"
        )
    if name in AUTH_ERRORS:
        return "Authentication to OpenCTI failed: check the API token and that the user's role allows API token usage"
    if name in FORBIDDEN_ERRORS:
        return "The OpenCTI user is not allowed to perform this request (requires 'Access knowledge')"
    return f"OpenCTI API error {name}: {message}"


def describe_error(exc: Exception, url: str) -> str | None:
    """Message for a known pycti / requests / argument error, None for an unexpected exception.

    Never includes the API token: only the server answer is echoed, never the text of a requests exception
    (an invalid header error quotes the Authorization header, i.e. the token).
    """
    if isinstance(exc, ArgumentError):
        return str(exc)
    if isinstance(exc, ConfigurationError):
        return f"Invalid module configuration: {exc}"
    if isinstance(exc, requests.exceptions.SSLError):
        return f"TLS verification failed for {url}: check verify_certificate / ca_certificate"
    if isinstance(exc, requests.exceptions.ConnectionError | requests.exceptions.Timeout):
        return f"Unable to reach OpenCTI at {url}: {exc}"
    if isinstance(exc, requests.exceptions.JSONDecodeError):
        return f"OpenCTI at {url} returned an answer that is not JSON (e.g. a proxy page): check the base URL"
    if isinstance(exc, requests.exceptions.RequestException):
        # InvalidHeader, InvalidURL...: the exception text may quote the request headers
        return f"Invalid request or answer from OpenCTI at {url} ({type(exc).__name__})"
    if isinstance(exc, OpenCTIHTTPError):
        parsed = _error_from_body(exc.text)
        if parsed is not None:
            return _describe_graphql_error(parsed)
        return f"OpenCTI returned an HTTP error (status {exc.status_code}): {exc.text[:MAX_HTTP_ERROR_LENGTH]}"
    if isinstance(exc, ValueError) and exc.args:
        detail = exc.args[0]
        if isinstance(detail, dict):
            return _describe_graphql_error(detail)
        if isinstance(detail, str):
            parsed = _error_from_body(detail)
            if parsed is not None:
                return _describe_graphql_error(parsed)
            return f"OpenCTI returned an HTTP error: {detail[:MAX_HTTP_ERROR_LENGTH]}"
    return None


def make_client(module: OpenCTIModule, log: Callable[[str, str], None]) -> OpenCTIApiClient:
    try:
        return build_client(module.configuration, log)
    except ValueError as exc:
        raise ConfigurationError(str(exc)) from exc


class OpenCTIAction(Action):
    """Base of the OpenCTI actions.

    Subclasses implement `run_action` (the SDK already uses `execute` as the entry point of every action).
    """

    module: OpenCTIModule

    @cached_property
    def client(self) -> OpenCTIApiClient:
        return make_client(self.module, lambda message, level: self.log(message, level=level))  # type: ignore[arg-type]

    def run_action(self, arguments: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def run(self, arguments: dict[str, Any]) -> dict[str, Any] | None:
        try:
            return self.run_action(arguments or {})
        except Exception as exc:
            message = describe_error(exc, self._url)
            if message is None:
                raise
            self.log(message, level="error")
            self.error(message)
            return None

    @property
    def _url(self) -> str:
        try:
            return str(self.module.configuration.base_url)
        except Exception:
            return "<unknown url>"

    def paginate(
        self, list_method: Callable[..., Any], limit: int, after: str | None, **kwargs: Any
    ) -> dict[str, Any]:
        return paginate(list_method, limit, after, **kwargs)

    @staticmethod
    def build_filter_group(
        filters: list[dict[str, Any]], user_filters: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        return build_filter_group(filters, user_filters)
