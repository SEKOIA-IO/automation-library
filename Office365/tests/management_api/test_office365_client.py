import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.parse import urlencode

import meteorjson
import pytest
from aiohttp import ClientConnectionError, ClientPayloadError
from aioresponses import CallbackResult, aioresponses
from yarl import URL

from office365.management_api.errors import (
    ApplicationAuthenticationFailed,
    FailedToActivateO365Subscription,
    FailedToActivateSomeO365Subscriptions,
    FailedToGetO365AuditContent,
    FailedToGetO365SubscriptionContents,
    FailedToListO365Subscriptions,
    SessionClosedError,
)
from office365.management_api.office365_client import Office365API

EXPECTED_SUBSCRIPTIONS = {"Audit.AzureActiveDirectory", "Audit.SharePoint", "Audit.General", "Audit.Exchange"}
BUSINESS_ERROR = meteorjson.dumps({"error": {"code": "error_code", "message": "error message"}})
TENANT_NOT_FOUND_ERROR = meteorjson.dumps(
    {
        "error": {
            "code": "AF10001",
            "message": "StartSubscription failed. Exception: DataServiceException: Tenant foo does not exist.",
        }
    }
)
ALREADY_ENABLED_ERROR = meteorjson.dumps(
    {"error": {"code": "AF20024", "message": "The subscription is already enabled. No property change."}}
)
CONTENT_URI = "https://manage.office.com/api/v1.0/f28ab78a-d401-4060-8012-736e373933eb/activity/feed/audit/42$04"


def make_content(index: int) -> dict:
    return {
        "contentType": "Audit.SharePoint",
        "contentId": f"content-{index}",
        "contentUri": f"{CONTENT_URI}{index}",
        "contentCreated": "2015-05-23T17:35:00.000Z",
        "contentExpiration": "2015-05-30T17:35:00.000Z",
    }


@pytest.fixture
def mocked_responses():
    with aioresponses() as m:
        yield m


@pytest.fixture
def base_url(tenant_id):
    return f"https://manage.office.com/api/v1.0/{tenant_id}/activity/feed"


@pytest.fixture(autouse=True)
def no_retry_sleep(monkeypatch):
    """Make the waits between the retries of the read calls instant, and count them"""
    sleep = AsyncMock()
    for call in (Office365API.list_subscriptions, Office365API._get_contents_page, Office365API.get_content):
        monkeypatch.setattr(call.retry, "sleep", sleep)
    return sleep


@pytest.fixture
async def client(mock_azure_authentication, tenant_id):
    client = Office365API(client_id="client_id", client_secret="client_secret", tenant_id=tenant_id)
    yield client
    await client.close()


def mock_list_subscriptions(mocked_responses, base_url, enabled: list[str]) -> None:
    mocked_responses.get(
        f"{base_url}/subscriptions/list",
        status=200,
        body=meteorjson.dumps([{"contentType": content_type, "status": "enabled"} for content_type in enabled]),
    )


def mock_start_subscription(mocked_responses, base_url, content_type: str, **response) -> None:
    mocked_responses.post(f"{base_url}/subscriptions/start?contentType={content_type}", **response)


@pytest.mark.parametrize(
    "auth_fixture,expected_message",
    [
        ("mock_azure_authentication_no_access_token", "Failed to get access token"),
        ("mock_azure_authentication_wrong_token_type", "Bearer Authentication not supported"),
    ],
)
async def test_authentication_failure(request, mocked_responses, tenant_id, auth_fixture, expected_message):
    request.getfixturevalue(auth_fixture)
    client = Office365API(client_id="client_id", client_secret="client_secret", tenant_id=tenant_id)

    try:
        with pytest.raises(ApplicationAuthenticationFailed, match=expected_message):
            await client.activate_subscriptions()
    finally:
        await client.close()


@pytest.mark.parametrize(
    "already_enabled,start_status,start_body",
    [
        pytest.param([], 200, meteorjson.dumps({"status": "enabled"}), id="all_activated"),
        pytest.param([], 400, ALREADY_ENABLED_ERROR, id="all_already_enabled_on_start"),
        pytest.param([], 200, "", id="empty_body"),
        pytest.param([], 200, "not json", id="invalid_json_body"),
        pytest.param(["Audit.SharePoint", "Audit.General"], 200, meteorjson.dumps({}), id="some_listed_as_enabled"),
        pytest.param(sorted(EXPECTED_SUBSCRIPTIONS), 200, "", id="all_listed_as_enabled"),
    ],
)
async def test_activate_subscriptions_should_succeed(
    client, mocked_responses, base_url, already_enabled, start_status, start_body
):
    mock_list_subscriptions(mocked_responses, base_url, already_enabled)
    for content_type in EXPECTED_SUBSCRIPTIONS - set(already_enabled):
        mock_start_subscription(mocked_responses, base_url, content_type, status=start_status, body=start_body)

    assert await client.activate_subscriptions() == EXPECTED_SUBSCRIPTIONS


@pytest.mark.parametrize(
    "response,expected_in_error,tenant_not_provisioned",
    [
        pytest.param({"status": 200, "body": BUSINESS_ERROR}, "error_code='error_code'", False, id="business_error"),
        pytest.param({"status": 400, "body": ""}, "status_code='400'", False, id="http_error"),
        pytest.param(
            {"status": 400, "body": TENANT_NOT_FOUND_ERROR}, "does not exist", True, id="tenant_not_provisioned"
        ),
        pytest.param(
            {"exception": ClientConnectionError("Connection reset")},
            "ClientConnectionError: Connection reset",
            False,
            id="transport_error",
        ),
        pytest.param({"exception": TimeoutError()}, "TimeoutError", False, id="timeout"),
    ],
)
async def test_activate_subscriptions_should_continue_after_a_failure(
    client, mocked_responses, base_url, response, expected_in_error, tenant_not_provisioned
):
    """A failure on one content type must not prevent the activation of the other content types."""
    mock_list_subscriptions(mocked_responses, base_url, [])
    mock_start_subscription(mocked_responses, base_url, "Audit.General", **response)
    for content_type in EXPECTED_SUBSCRIPTIONS - {"Audit.General"}:
        mock_start_subscription(mocked_responses, base_url, content_type, status=200, body=meteorjson.dumps({}))

    with pytest.raises(FailedToActivateSomeO365Subscriptions) as exc_info:
        await client.activate_subscriptions()

    error = exc_info.value
    assert set(error.failures) == {"Audit.General"}
    assert error.active_content_types == EXPECTED_SUBSCRIPTIONS - {"Audit.General"}
    assert error.is_tenant_not_provisioned is tenant_not_provisioned
    assert "content_type='Audit.General'" in str(error)
    assert expected_in_error in str(error)


async def test_list_subscriptions_should_succeed(client, mocked_responses, base_url):
    mocked_responses.get(
        f"{base_url}/subscriptions/list",
        status=200,
        body=meteorjson.dumps(
            [
                {"contentType": "Audit.SharePoint", "status": "enabled"},
                {"contentType": "Audit.Exchange", "status": "Enabled"},
                {"contentType": "Audit.General", "status": "disabled"},
            ]
        ),
    )

    assert sorted(await client.list_subscriptions()) == ["Audit.Exchange", "Audit.SharePoint"]


@pytest.mark.parametrize(
    "response",
    [
        pytest.param({"status": 200, "body": BUSINESS_ERROR}, id="business_error"),
        pytest.param({"status": 400, "body": ""}, id="http_error"),
        pytest.param({"status": 200, "body": "not json", "content_type": "application/json"}, id="invalid_json"),
        pytest.param({"exception": ClientConnectionError("Connector is closed.")}, id="transport_error"),
        pytest.param({"exception": TimeoutError()}, id="timeout"),
        pytest.param({"status": 504, "body": ""}, id="transient_http_error"),
    ],
)
async def test_list_subscriptions_should_raise_on_error(client, mocked_responses, base_url, response):
    mocked_responses.get(f"{base_url}/subscriptions/list", repeat=True, **response)

    with pytest.raises(FailedToListO365Subscriptions):
        await client.list_subscriptions()


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param({"status": 503, "headers": {"Retry-After": "7"}}, id="transient_http_error"),
        pytest.param({"exception": ClientConnectionError("connection reset")}, id="transport_error"),
    ],
)
async def test_list_subscriptions_should_retry_on_transient_errors(
    client, mocked_responses, base_url, no_retry_sleep, failure
):
    mocked_responses.get(f"{base_url}/subscriptions/list", **failure)
    mock_list_subscriptions(mocked_responses, base_url, ["Audit.General"])

    assert await client.list_subscriptions() == ["Audit.General"]
    assert no_retry_sleep.await_count == 1


@pytest.mark.parametrize(
    "response",
    [
        pytest.param({"status": 400, "body": ""}, id="http_error"),
        pytest.param({"status": 200, "body": "not json", "content_type": "application/json"}, id="invalid_json"),
    ],
)
async def test_list_subscriptions_should_not_retry_on_permanent_errors(
    client, mocked_responses, base_url, no_retry_sleep, response
):
    mocked_responses.get(f"{base_url}/subscriptions/list", **response)

    with pytest.raises(FailedToListO365Subscriptions):
        await client.list_subscriptions()

    no_retry_sleep.assert_not_awaited()


@pytest.mark.parametrize(
    "start_time,end_time,publisher_id",
    [
        pytest.param(None, None, None, id="no_parameters"),
        pytest.param(
            datetime(2026, 11, 24, tzinfo=UTC), datetime(2026, 11, 25, tzinfo=UTC), None, id="datetime_parameters"
        ),
        pytest.param("2026-11-24T00:00:00", "2026-11-25T00:00:00", "publisher", id="str_parameters_and_publisher"),
    ],
)
async def test_get_subscription_contents_should_succeed(
    client, mocked_responses, base_url, start_time, end_time, publisher_id
):
    client._publisher_id = publisher_id
    params: dict[str, str] = {"contentType": "Audit.SharePoint"}
    if publisher_id:
        params["PublisherIdentifier"] = publisher_id
    if start_time:
        params["startTime"] = start_time if isinstance(start_time, str) else start_time.isoformat("T")
    if end_time:
        params["endTime"] = end_time if isinstance(end_time, str) else end_time.isoformat("T")
    url = f"{base_url}/subscriptions/content?{urlencode(params)}"
    mocked_responses.get(url, status=200, body=meteorjson.dumps([make_content(1), make_content(2)]))

    pages = [page async for page in client.get_subscription_contents("Audit.SharePoint", start_time, end_time)]

    assert pages == [[make_content(1), make_content(2)]]
    mocked_responses.assert_called_with(url, headers={"Authorization": "Bearer access_token"})


async def test_get_subscription_contents_with_pagination_should_succeed(client, mocked_responses, base_url):
    next_page_uri = f"{base_url}/subscriptions/content?contentType=Audit.SharePoint&nextPage=2015101900R022885001761"
    mocked_responses.get(
        f"{base_url}/subscriptions/content?contentType=Audit.SharePoint",
        status=200,
        body=meteorjson.dumps([make_content(1), make_content(2)]),
        headers={"NextPageUri": next_page_uri},
    )
    mocked_responses.get(next_page_uri, status=200, body=meteorjson.dumps([make_content(3)]))

    pages = [page async for page in client.get_subscription_contents("Audit.SharePoint")]

    assert pages == [[make_content(1), make_content(2)], [make_content(3)]]


@pytest.mark.parametrize(
    "status,body",
    [
        pytest.param(200, BUSINESS_ERROR, id="business_error"),
        pytest.param(400, "", id="http_error"),
    ],
)
async def test_get_subscription_contents_should_raise_on_error(
    client, mocked_responses, base_url, no_retry_sleep, status, body
):
    mocked_responses.get(f"{base_url}/subscriptions/content?contentType=Audit.SharePoint", status=status, body=body)

    with pytest.raises(FailedToGetO365SubscriptionContents):
        await anext(client.get_subscription_contents("Audit.SharePoint"))

    no_retry_sleep.assert_not_awaited()


@pytest.mark.parametrize(
    "failure,expected_wait",
    [
        pytest.param({"status": 429, "headers": {"Retry-After": "7"}}, 7.0, id="throttling"),
        pytest.param({"exception": TimeoutError()}, 2, id="timeout"),
    ],
)
async def test_get_subscription_contents_should_retry_only_the_failed_page(
    client, mocked_responses, base_url, no_retry_sleep, failure, expected_wait
):
    first_page_uri = f"{base_url}/subscriptions/content?contentType=Audit.SharePoint"
    next_page_uri = f"{first_page_uri}&nextPage=2"
    mocked_responses.get(
        first_page_uri, status=200, body=meteorjson.dumps([make_content(1)]), headers={"NextPageUri": next_page_uri}
    )
    mocked_responses.get(next_page_uri, **failure)
    mocked_responses.get(next_page_uri, status=200, body=meteorjson.dumps([make_content(2)]))

    pages = [page async for page in client.get_subscription_contents("Audit.SharePoint")]

    assert pages == [[make_content(1)], [make_content(2)]]
    no_retry_sleep.assert_awaited_once_with(expected_wait)
    assert len(mocked_responses.requests[("GET", URL(first_page_uri))]) == 1
    assert len(mocked_responses.requests[("GET", URL(next_page_uri))]) == 2


async def test_get_content_should_succeed(client, mocked_responses):
    events = [
        {"Id": "80c76bd2-9d81-4c57-a97a-accfc3443dca", "Operation": "PasswordLogonInitialAuthUsingPassword"},
        {"Id": "4e655d3f-35fa-42e0-b050-264b2d255c7a", "Operation": "PasswordLogonInitialAuthUsingPassword"},
    ]
    mocked_responses.get(CONTENT_URI, status=200, body=meteorjson.dumps(events))

    assert await client.get_content(CONTENT_URI) == events


@pytest.mark.parametrize(
    "status,body",
    [
        pytest.param(200, BUSINESS_ERROR, id="business_error"),
        pytest.param(400, "", id="http_error"),
    ],
)
async def test_get_content_should_raise_on_error(client, mocked_responses, status, body):
    mocked_responses.get(CONTENT_URI, status=status, body=body)

    with pytest.raises(FailedToGetO365AuditContent):
        await client.get_content(CONTENT_URI)


@pytest.mark.parametrize(
    "failures",
    [
        pytest.param(
            [{"status": 504, "body": "<html>Gateway Timeout</html>"}, {"status": 429}], id="transient_http_errors"
        ),
        pytest.param(
            [{"exception": ClientConnectionError("connection reset")}, {"status": 500}], id="connection_error"
        ),
        pytest.param([{"exception": TimeoutError()}, {"status": 502}], id="timeout"),
    ],
)
async def test_get_content_should_retry_on_transient_errors(client, mocked_responses, no_retry_sleep, failures):
    events = [{"Id": "1"}]
    for failure in failures:
        mocked_responses.get(CONTENT_URI, **failure)
    mocked_responses.get(CONTENT_URI, status=200, body=meteorjson.dumps(events))

    assert await client.get_content(CONTENT_URI) == events
    assert no_retry_sleep.await_count == len(failures)


@pytest.mark.parametrize(
    "status,expected_retries",
    [
        pytest.param(504, 4, id="transient_error_persists"),
        pytest.param(400, 0, id="client_error_is_not_retried"),
    ],
)
async def test_get_content_should_raise_when_the_error_persists(
    client, mocked_responses, no_retry_sleep, status, expected_retries
):
    mocked_responses.get(CONTENT_URI, status=status, repeat=True)

    with pytest.raises(FailedToGetO365AuditContent) as exc_info:
        await client.get_content(CONTENT_URI)

    assert exc_info.value.context["status_code"] == status
    assert no_retry_sleep.await_count == expected_retries


@pytest.mark.parametrize(
    "retry_after,expected_wait",
    [
        pytest.param("30", 30.0, id="seconds"),
        pytest.param("3600", 120.0, id="capped"),
        pytest.param("Wed, 21 Oct 2026 07:28:00 GMT", 2, id="http_date_falls_back_to_exponential_backoff"),
    ],
)
async def test_get_content_should_wait_retry_after_on_throttling(
    client, mocked_responses, no_retry_sleep, retry_after, expected_wait
):
    events = [{"Id": "1"}]
    mocked_responses.get(CONTENT_URI, status=429, headers={"Retry-After": retry_after})
    mocked_responses.get(CONTENT_URI, status=200, body=meteorjson.dumps(events))

    assert await client.get_content(CONTENT_URI) == events
    no_retry_sleep.assert_awaited_once_with(expected_wait)


async def call_list_subscriptions(client: Office365API):
    return await client.list_subscriptions()


async def call_activate_subscriptions(client: Office365API):
    return await client.activate_subscriptions()


async def call_get_subscription_contents(client: Office365API):
    return await anext(client.get_subscription_contents("Audit.SharePoint"))


async def call_get_content(client: Office365API):
    return await client.get_content(CONTENT_URI)


CLIENT_CALLS = [
    pytest.param(call_list_subscriptions, "get", id="list_subscriptions"),
    pytest.param(call_activate_subscriptions, "post", id="activate_subscriptions"),
    pytest.param(call_get_subscription_contents, "get", id="get_subscription_contents"),
    pytest.param(call_get_content, "get", id="get_content"),
]


@pytest.mark.parametrize("call,_http_method", CLIENT_CALLS)
async def test_calls_raise_session_closed_after_close(client, call, _http_method):
    await client.close()

    with pytest.raises(SessionClosedError):
        await call(client)


@pytest.mark.parametrize("call,http_method", CLIENT_CALLS)
@pytest.mark.parametrize(
    "runtime_error,expected_exception",
    [
        pytest.param(RuntimeError("Session is closed"), SessionClosedError, id="session_closed"),
        pytest.param(RuntimeError("Something else"), RuntimeError, id="other_runtime_error"),
    ],
)
async def test_calls_translate_runtime_errors(client, call, http_method, runtime_error, expected_exception):
    """A RuntimeError raised mid-request is translated only when it is about a closed session."""
    # Skip token refresh so we exercise the request path, not _authenticate_client.
    client._token_expiration = time.time() + 3600
    client.list_subscriptions = AsyncMock(return_value=[]) if http_method == "post" else client.list_subscriptions
    setattr(client._session, http_method, AsyncMock(side_effect=runtime_error))

    with pytest.raises(expected_exception) as exc_info:
        await call(client)

    assert type(exc_info.value) is expected_exception


async def test_fresh_session_renews_expired_token(client, mocked_responses, base_url):
    client._token_expiration = 0
    mock_list_subscriptions(mocked_responses, base_url, [])

    await client.list_subscriptions()

    assert client._session.headers["Authorization"] == "Bearer access_token"


@pytest.mark.parametrize(
    "tenant_id,expected_url",
    [
        pytest.param("my-tenant", "https://login.microsoftonline.com/my-tenant", id="tenant_id"),
        pytest.param(None, "https://login.microsoftonline.com/common", id="no_tenant_id"),
    ],
)
def test_normalize_office365_url(tenant_id, expected_url):
    client = SimpleNamespace(tenant_id=tenant_id)

    assert Office365API._normalize_office365_url(client) == expected_url  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "status,body,expected_actionable",
    [
        pytest.param(
            401,
            meteorjson.dumps(
                {"error": {"code": "AF10001", "message": "The permission set () sent in the request..."}}
            ),
            True,
            id="permission_error",
        ),
        pytest.param(400, BUSINESS_ERROR, False, id="business_error"),
    ],
)
async def test_activate_subscription_keeps_the_http_status_of_json_errors(
    client, mocked_responses, base_url, status, body, expected_actionable
):
    mock_start_subscription(mocked_responses, base_url, "Audit.General", status=status, body=body)

    async with client._fresh_session() as session:
        with pytest.raises(FailedToActivateO365Subscription) as exc_info:
            await client._activate_subscription(session, "Audit.General")

    assert exc_info.value.context["status_code"] == status
    assert exc_info.value.is_actionable is expected_actionable


@pytest.mark.parametrize("status", [pytest.param(200, id="success_status"), pytest.param(500, id="error_status")])
async def test_activate_subscription_reports_body_read_errors(client, status):
    response = SimpleNamespace(
        status=status,
        json=AsyncMock(side_effect=ClientPayloadError("Response payload is not completed")),
        text=AsyncMock(side_effect=AssertionError("the body must not be read again")),
    )
    session = SimpleNamespace(post=AsyncMock(return_value=response))

    with pytest.raises(FailedToActivateO365Subscription) as exc_info:
        await client._activate_subscription(session, "Audit.General")

    assert exc_info.value.context == {
        "content_type": "Audit.General",
        "status_code": status,
        "error_message": "ClientPayloadError: Response payload is not completed",
    }


READ_CALLS = [
    pytest.param(call_list_subscriptions, FailedToListO365Subscriptions, id="list_subscriptions"),
    pytest.param(call_get_subscription_contents, FailedToGetO365SubscriptionContents, id="get_subscription_contents"),
    pytest.param(call_get_content, FailedToGetO365AuditContent, id="get_content"),
]


def patch_session_with_unreadable_body(client: Office365API, *responses: SimpleNamespace):
    """Serve the given responses, whose body may not be readable, without going through the network"""
    session = SimpleNamespace(get=AsyncMock(side_effect=list(responses)))

    @asynccontextmanager
    async def fresh_session():
        yield session

    return patch.object(client, "_fresh_session", fresh_session)


@pytest.mark.parametrize("call,expected_exception", READ_CALLS)
@pytest.mark.parametrize(
    "text_error",
    [
        pytest.param(ClientPayloadError("Response payload is not completed"), id="payload_error"),
        pytest.param(TimeoutError(), id="timeout"),
    ],
)
async def test_read_calls_keep_the_http_status_when_the_body_is_unreadable(
    client, no_retry_sleep, call, expected_exception, text_error
):
    response = SimpleNamespace(status=403, headers={}, text=AsyncMock(side_effect=text_error))

    with patch_session_with_unreadable_body(client, response), pytest.raises(expected_exception) as exc_info:
        await call(client)

    error = exc_info.value
    assert error.context["status_code"] == 403
    assert error.context["body"].startswith(f"<unreadable body: {type(text_error).__name__}")
    assert error.is_actionable
    # A permission error is not retried, even when its body could not be read
    no_retry_sleep.assert_not_awaited()


@pytest.mark.parametrize("call,_expected_exception", READ_CALLS)
async def test_read_calls_honour_retry_after_when_the_body_is_unreadable(
    client, no_retry_sleep, call, _expected_exception
):
    throttled = SimpleNamespace(
        status=429,
        headers={"Retry-After": "30"},
        text=AsyncMock(side_effect=ClientPayloadError("Response payload is not completed")),
    )
    ok = SimpleNamespace(
        status=200,
        headers={},
        json=AsyncMock(return_value=[{"contentType": "Audit.General", "status": "enabled"}]),
    )

    with patch_session_with_unreadable_body(client, throttled, ok):
        await call(client)

    no_retry_sleep.assert_awaited_once_with(30.0)


UNAUTHORIZED_ERROR = meteorjson.dumps({"error": {"code": "AF10001", "message": "Token is invalid."}})
UNAUTHORIZED_EXCEPTIONS = {
    "list_subscriptions": FailedToListO365Subscriptions,
    "activate_subscriptions": FailedToActivateSomeO365Subscriptions,
    "get_subscription_contents": FailedToGetO365SubscriptionContents,
    "get_content": FailedToGetO365AuditContent,
}


def unauthorized_call_target(call_name: str, client: Office365API, base_url: str) -> tuple[str, str, object]:
    """Return the HTTP method, the URL and a successful body of the request of a client call"""
    if call_name == "activate_subscriptions":
        client.list_subscriptions = AsyncMock(return_value=list(EXPECTED_SUBSCRIPTIONS - {"Audit.General"}))
        return "post", f"{base_url}/subscriptions/start?contentType=Audit.General", {}
    if call_name == "list_subscriptions":
        return "get", f"{base_url}/subscriptions/list", []
    if call_name == "get_subscription_contents":
        return "get", f"{base_url}/subscriptions/content?contentType=Audit.SharePoint", []
    return "get", CONTENT_URI, []


@pytest.mark.parametrize("call,_http_method", CLIENT_CALLS)
async def test_calls_retry_once_with_a_new_token_on_unauthorized(
    client, mocked_responses, requests_mock, base_url, tenant_id, no_retry_sleep, request, call, _http_method
):
    """A 401 (token rejected by Microsoft) is retried with a new token, instead of failing the call"""
    # Long-lived tokens, so that MSAL caches them: the retry must not reuse the rejected one
    token_endpoint = requests_mock.post(
        f"https://login.microsoftonline.com/{tenant_id}/oauth2/token",
        [
            {"json": {"access_token": "rejected", "token_type": "Bearer", "expires_in": 3600}},
            {"json": {"access_token": "new", "token_type": "Bearer", "expires_in": 3600}},
        ],
    )
    method, url, success = unauthorized_call_target(request.node.callspec.id, client, base_url)
    sent_tokens: list[str] = []

    def microsoft(_url, **_kwargs) -> CallbackResult:
        """Reject the requests sent with the rejected token, and only them"""
        authorization = client._session.headers["Authorization"]
        sent_tokens.append(authorization)
        if authorization == "Bearer rejected":
            return CallbackResult(status=401, body=UNAUTHORIZED_ERROR)
        return CallbackResult(status=200, body=meteorjson.dumps(success))

    getattr(mocked_responses, method)(url, callback=microsoft, repeat=True)

    await call(client)

    assert sent_tokens == ["Bearer rejected", "Bearer new"]
    assert token_endpoint.call_count == 2
    no_retry_sleep.assert_not_awaited()


@pytest.mark.parametrize("call,_http_method", CLIENT_CALLS)
async def test_calls_raise_when_unauthorized_persists(client, mocked_responses, base_url, request, call, _http_method):
    """A 401 that persists with a new token is raised, as an error that needs an action from the customer"""
    method, url, _success = unauthorized_call_target(request.node.callspec.id, client, base_url)
    getattr(mocked_responses, method)(url, status=401, body=UNAUTHORIZED_ERROR, repeat=True)

    expected_exception = UNAUTHORIZED_EXCEPTIONS[request.node.callspec.id]
    with (
        patch.object(client, "reset_token", wraps=client.reset_token) as reset_token,
        pytest.raises(expected_exception) as exc_info,
    ):
        await call(client)

    reset_token.assert_called_once_with()
    assert len(mocked_responses.requests[(method.upper(), URL(url))]) == 2
    error = exc_info.value
    if isinstance(error, FailedToActivateSomeO365Subscriptions):
        error = error.failures["Audit.General"]
    assert error.is_unauthorized
    assert error.is_actionable


async def test_reset_token_requests_a_new_token_instead_of_the_cached_one(client, requests_mock, tenant_id):
    """MSAL caches the access tokens: without the reset, it would return the token rejected by Microsoft"""
    token_endpoint = requests_mock.post(
        f"https://login.microsoftonline.com/{tenant_id}/oauth2/token",
        [
            {"json": {"access_token": "rejected", "token_type": "Bearer", "expires_in": 3600}},
            {"json": {"access_token": "new", "token_type": "Bearer", "expires_in": 3600}},
        ],
    )
    await client._authenticate_client()

    # a forced renewal is served by the MSAL cache
    client._token_expiration = 0.0
    await client._authenticate_client()
    assert client._session.headers["Authorization"] == "Bearer rejected"
    assert token_endpoint.call_count == 1

    client.reset_token()

    assert client._token_expiration == 0.0
    await client._authenticate_client()
    assert client._session.headers["Authorization"] == "Bearer new"
    assert token_endpoint.call_count == 2
