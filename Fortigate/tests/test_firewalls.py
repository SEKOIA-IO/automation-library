import json
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
import requests_mock

from fortigate.action_fortigate_add_fqdn import FortigateAddFQDNAction
from fortigate.action_fortigate_add_ip_address import FortigateAddIPAction
from fortigate.action_fortigate_disable_local_user import FortigateDisableLocalUserAction
from fortigate.firewalls import FirewallOutcome, categorize_error, categorize_response_error
from tests.conftest import API_KEYS, FIREWALLS, firewall_url

# (action class, arguments, HTTP method, API path, operation in the messages)
ACTIONS = [
    pytest.param(
        FortigateAddIPAction,
        {"name": "Test Playbook Sekoia", "ip": "164.132.41.176"},
        "POST",
        "firewall/address/",
        "add the IP address 164.132.41.176",
        id="add_ip_address",
    ),
    pytest.param(
        FortigateAddFQDNAction,
        {"name": "test4", "fqdn": "example.com"},
        "POST",
        "firewall/address/",
        "add the FQDN example.com",
        id="add_fqdn",
    ),
    pytest.param(
        FortigateDisableLocalUserAction,
        {"name": "test"},
        "PUT",
        "user/local/test",
        "disable the local user account test",
        id="disable_local_user",
    ),
]


def make_action(action_class, module_configuration):
    action = action_class()
    action.module.configuration = module_configuration
    return action


def mock_firewall(mock, method: str, firewall: dict, path: str, **response):
    mock.register_uri(method, firewall_url(firewall, path), **response)


def assert_no_secret(action, results):
    """The API keys must appear neither in the logs nor in the results nor in the error"""
    exposed = json.dumps([action._logs, results, action.error_message], default=str)
    for api_key in API_KEYS:
        assert api_key not in exposed


@pytest.mark.parametrize("action_class,arguments,method,path,operation", ACTIONS)
def test_action_succeeds_on_all_firewalls(module_configuration, action_class, arguments, method, path, operation):
    action = make_action(action_class, module_configuration)

    with requests_mock.Mocker() as mock:
        for firewall in FIREWALLS:
            mock_firewall(mock, method, firewall, path, json={"status": "success", "http_status": 200})
        results = action.run(arguments)

    assert action.error_message is None
    assert results["firewalls"] == [
        {"firewall": "31.70.249.199:4443", "vdom": "root", "success": True, "error": None, "status_code": None},
        {"firewall": "31.70.249.200:443", "vdom": "DCI", "success": True, "error": None, "status_code": None},
    ]
    assert [log["level"] for log in action._logs] == ["info", "info"]
    assert action._logs[0]["message"] == f"Succeeded to {operation} on 31.70.249.199:4443"
    assert_no_secret(action, results)


@pytest.mark.parametrize("action_class,arguments,method,path,operation", ACTIONS)
def test_action_reports_partial_failures(module_configuration, action_class, arguments, method, path, operation):
    """When some firewalls fail, the action succeeds and reports the failures per firewall"""
    action = make_action(action_class, module_configuration)

    with requests_mock.Mocker() as mock:
        mock_firewall(mock, method, FIREWALLS[0], path, json={"status": "success", "http_status": 200})
        mock_firewall(mock, method, FIREWALLS[1], path, status_code=404, json={"status": "error", "http_status": 404})
        results = action.run(arguments)

    assert action.error_message is None
    assert [firewall["success"] for firewall in results["firewalls"]] == [True, False]
    assert results["firewalls"][1] == {
        "firewall": "31.70.249.200:443",
        "vdom": "DCI",
        "success": False,
        "error": "not_found",
        "status_code": 404,
    }

    error_log = next(log for log in action._logs if log["level"] == "error")
    assert error_log["message"] == f"Failed to {operation} on 31.70.249.200:443"
    assert error_log["error"] == "not_found"
    assert error_log["status_code"] == 404
    warning_log = next(log for log in action._logs if log["level"] == "warning")
    assert warning_log["message"] == (
        f"Failed to {operation} on 1 of 2 firewalls: 31.70.249.200:443 (VDOM DCI): not_found (HTTP 404)"
    )
    assert_no_secret(action, results)


@pytest.mark.parametrize("action_class,arguments,method,path,operation", ACTIONS)
def test_action_fails_when_all_firewalls_fail(module_configuration, action_class, arguments, method, path, operation):
    action = make_action(action_class, module_configuration)

    with requests_mock.Mocker() as mock:
        mock_firewall(mock, method, FIREWALLS[0], path, exc=requests.exceptions.ConnectTimeout)
        mock_firewall(mock, method, FIREWALLS[1], path, status_code=404, json={"status": "error", "http_status": 404})
        results = action.run(arguments)

    assert action.error_message == (
        f"Failed to {operation} on all the firewalls: "
        "31.70.249.199:4443 (VDOM root): timeout; 31.70.249.200:443 (VDOM DCI): not_found (HTTP 404)"
    )
    assert [firewall["error"] for firewall in results["firewalls"]] == ["timeout", "not_found"]
    assert [log["level"] for log in action._logs] == ["error", "error"]
    assert_no_secret(action, results)


@pytest.mark.parametrize("action_class,arguments,method,path,operation", ACTIONS)
def test_action_fails_without_firewall(action_class, arguments, method, path, operation):
    action = make_action(action_class, {"firewalls": []})

    with requests_mock.Mocker() as mock:
        results = action.run(arguments)

    assert mock.call_count == 0
    assert action.error_message == f"Failed to {operation}: no firewall is configured in the module"
    assert results["firewalls"] == []


@pytest.mark.parametrize("action_class,arguments,method,path,operation", ACTIONS)
def test_action_sends_the_api_key_of_each_firewall(
    module_configuration, action_class, arguments, method, path, operation
):
    action = make_action(action_class, module_configuration)

    with requests_mock.Mocker() as mock:
        for firewall in FIREWALLS:
            mock_firewall(mock, method, firewall, path, json={"status": "success"})
        action.run(arguments)

    assert [request.headers["Authorization"] for request in mock.request_history] == [
        f"Bearer {api_key}" for api_key in API_KEYS
    ]
    # `request.qs` lowercases the values: read the query of the URL to check the case of the VDOM
    assert [parse_qs(urlsplit(request.url).query) for request in mock.request_history] == [
        {"vdom": ["root"]},
        {"vdom": ["DCI"]},
    ]


@pytest.mark.parametrize("action_class,arguments,method,path,operation", ACTIONS)
def test_action_fails_on_an_error_in_a_successful_response(
    module_configuration, action_class, arguments, method, path, operation
):
    """A FortiGate may report an error in the body of a response with a successful HTTP status"""
    action = make_action(action_class, module_configuration)

    with requests_mock.Mocker() as mock:
        mock_firewall(mock, method, FIREWALLS[0], path, json={"status": "error", "http_status": 424, "error": -3})
        mock_firewall(mock, method, FIREWALLS[1], path, json={"status": "error", "http_status": 404})
        results = action.run(arguments)

    assert action.error_message == (
        f"Failed to {operation} on all the firewalls: "
        "31.70.249.199:4443 (VDOM root): api_error (HTTP 424); 31.70.249.200:443 (VDOM DCI): not_found (HTTP 404)"
    )
    assert [firewall["success"] for firewall in results["firewalls"]] == [False, False]
    assert_no_secret(action, results)


def json_response(body: str, status_code: int = 200) -> requests.Response:
    response = requests.Response()
    response.status_code = status_code
    response._content = body.encode()
    return response


@pytest.mark.parametrize(
    "response,expected",
    [
        pytest.param(json_response('{"status": "success", "http_status": 200}'), None, id="success"),
        pytest.param(json_response(""), None, id="empty_body"),
        pytest.param(json_response("not json"), None, id="not_json"),
        pytest.param(json_response('["error"]'), None, id="not_an_object"),
        pytest.param(json_response('{"status": "error", "http_status": 403}'), ("permission", 403), id="http_403"),
        pytest.param(json_response('{"status": "error", "http_status": 500}'), ("api_error", 500), id="http_500"),
        pytest.param(json_response('{"status": "error"}', 200), ("api_error", 200), id="without_http_status"),
    ],
)
def test_categorize_response_error(response, expected):
    assert categorize_response_error(response) == expected


def http_error(status_code: int) -> requests.exceptions.HTTPError:
    response = requests.Response()
    response.status_code = status_code
    return requests.exceptions.HTTPError(f"{status_code} Error", response=response)


@pytest.mark.parametrize(
    "error,expected",
    [
        pytest.param(http_error(401), ("authentication", 401), id="http_401"),
        pytest.param(http_error(403), ("permission", 403), id="http_403"),
        pytest.param(http_error(404), ("not_found", 404), id="http_404"),
        pytest.param(http_error(500), ("http_error", 500), id="http_500"),
        pytest.param(
            requests.exceptions.HTTPError("no response"), ("unexpected_error: HTTPError", None), id="no_response"
        ),
        pytest.param(requests.exceptions.ReadTimeout(), ("timeout", None), id="read_timeout"),
        pytest.param(requests.exceptions.ConnectTimeout(), ("timeout", None), id="connect_timeout"),
        pytest.param(requests.exceptions.SSLError(), ("certificate_error", None), id="ssl_error"),
        pytest.param(requests.exceptions.ConnectionError(), ("connection_error", None), id="connection_error"),
        pytest.param(TypeError("bad configuration"), ("unexpected_error: TypeError", None), id="unexpected_error"),
    ],
)
def test_categorize_error(error, expected):
    assert categorize_error(error) == expected


@pytest.mark.parametrize(
    "outcome,expected",
    [
        pytest.param(
            FirewallOutcome(firewall="1.2.3.4:443", vdom="root", success=False, error="timeout"),
            "1.2.3.4:443 (VDOM root): timeout",
            id="without_status_code",
        ),
        pytest.param(
            FirewallOutcome(firewall="1.2.3.4:443", vdom="DCI", success=False, error="not_found", status_code=404),
            "1.2.3.4:443 (VDOM DCI): not_found (HTTP 404)",
            id="with_status_code",
        ),
    ],
)
def test_describe_outcome(outcome, expected):
    assert outcome.describe() == expected
