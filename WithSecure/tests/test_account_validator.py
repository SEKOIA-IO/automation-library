from unittest.mock import Mock

import pytest
import requests

from withsecure import WithSecureModule
from withsecure.account_validator import WithSecureAccountValidator
from withsecure.client.auth import API_AUTHENTICATION_URL
from withsecure.constants import API_LIST_DEVICES_URL, API_SECURITY_EVENTS_URL


@pytest.fixture
def validator(data_storage):
    module = WithSecureModule()
    module.configuration = {"client_id": " fusion_0000 ", "secret": "0000"}
    validator = WithSecureAccountValidator(module=module, data_path=data_storage)
    validator.log = Mock()
    validator.error = Mock()
    return validator


@pytest.fixture
def token(requests_mock):
    return requests_mock.post(API_AUTHENTICATION_URL, json={"access_token": "token", "expires_in": 1799})


def assert_failed(validator, *expected: str) -> None:
    assert validator.log.call_args.kwargs["level"] == "error"
    validator.error.assert_called_once()
    message = validator.error.call_args.args[0]
    for text in expected:
        assert text in message
    assert "0000" not in message.replace("fusion_0000", "")


def test_validate_success(validator, token, requests_mock):
    devices = requests_mock.get(API_LIST_DEVICES_URL, json={"items": []})
    events = requests_mock.post(API_SECURITY_EVENTS_URL, json={"items": []})

    assert validator.validate() is True

    assert token.last_request.text == "grant_type=client_credentials&scope=connect.api.read"
    assert token.last_request.headers["Authorization"].startswith("Basic ")
    assert devices.last_request.qs == {"limit": ["1"]}
    assert devices.last_request.headers["Authorization"] == "Bearer token"
    assert "persistenceTimestampStart=" in events.last_request.text
    assert "limit=1" in events.last_request.text
    assert events.last_request.headers["Authorization"] == "Bearer token"
    validator.error.assert_not_called()


@pytest.mark.parametrize(
    "status,payload,expected",
    [
        (401, {"error_description": "Invalid credentials", "error": "invalid_client"}, "Invalid credentials"),
        (400, {"error_description": "Scope not allowed for the client", "error": "invalid_scope"}, "Scope not"),
    ],
)
def test_validate_authentication_refused(validator, requests_mock, status, payload, expected):
    requests_mock.post(API_AUTHENTICATION_URL, status_code=status, json=payload)

    assert validator.validate() is False
    assert_failed(validator, str(status), expected, "client ID and the secret", "connect.api.read")


def test_validate_authentication_server_error(validator, requests_mock):
    requests_mock.post(API_AUTHENTICATION_URL, status_code=503, text="<html>" + "x" * 1000 + "</html>")

    assert validator.validate() is False
    assert_failed(validator, "503")
    assert len(validator.error.call_args.args[0]) < 400


def test_validate_authentication_without_token(validator, requests_mock):
    requests_mock.post(API_AUTHENTICATION_URL, json={"expires_in": 1799})

    assert validator.validate() is False
    assert_failed(validator, "no access token")


@pytest.mark.parametrize("status", [401, 403])
def test_validate_devices_forbidden(validator, token, requests_mock, status):
    requests_mock.get(API_LIST_DEVICES_URL, status_code=status, json={"message": "Unauthorized."})

    assert validator.validate() is False
    assert_failed(validator, "not allowed to list the devices", str(status), "Unauthorized.")


def test_validate_events_forbidden(validator, token, requests_mock):
    requests_mock.get(API_LIST_DEVICES_URL, json={"items": []})
    requests_mock.post(API_SECURITY_EVENTS_URL, status_code=403, json={"message": "Forbidden."})

    assert validator.validate() is False
    assert_failed(validator, "not allowed to read the security events", "403")


def test_validate_devices_server_error(validator, token, requests_mock):
    requests_mock.get(API_LIST_DEVICES_URL, status_code=500, text="boom")
    events = requests_mock.post(API_SECURITY_EVENTS_URL, json={"items": []})

    assert validator.validate() is False
    assert_failed(validator, "failed to list the devices", "500", "boom")
    assert not events.called


@pytest.mark.parametrize(
    "error,expected",
    [
        (requests.exceptions.ConnectTimeout, "Timeout while trying to authenticate"),
        (requests.exceptions.SSLError("bad certificate"), "TLS error while trying to authenticate"),
        (requests.exceptions.ConnectionError("unreachable"), "Unable to reach the WithSecure API to authenticate"),
        (ValueError(), "Unexpected error while trying to authenticate: ValueError()"),
    ],
)
def test_validate_network_errors(validator, requests_mock, error, expected):
    requests_mock.post(API_AUTHENTICATION_URL, exc=error)

    assert validator.validate() is False
    assert_failed(validator, expected)
