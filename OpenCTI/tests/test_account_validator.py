from unittest.mock import Mock

import pytest
import requests

from opencti_modules import OpenCTIModule
from opencti_modules.account_validator import OpenCTIAccountValidator
from tests.conftest import BASE_URL, GRAPHQL_URL, INCOMPATIBLE_BODY, TOKEN, connection, graphql_error


@pytest.fixture
def make_validator(symphony_storage):
    def factory(**configuration):
        module = OpenCTIModule()
        module.configuration = {"base_url": BASE_URL, "api_token": TOKEN, **configuration}
        validator = OpenCTIAccountValidator(module=module, data_path=symphony_storage)
        validator.error = Mock()
        validator.log = Mock()
        return validator

    return factory


def test_validate_success(make_validator, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("markingDefinitions", [{"id": "m1"}]))
    validator = make_validator()

    assert validator.validate() is True
    request = requests_mock.last_request
    assert "query MarkingDefinitions" in request.json()["query"]
    assert request.json()["variables"]["first"] == 1
    assert requests_mock.call_count == 1
    validator.error.assert_not_called()


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (
            {"json": graphql_error("AUTH_REQUIRED", "You must be logged in to do this.", 401)},
            "Authentication to OpenCTI failed: check the API token and that the user's role allows API token usage",
        ),
        ({"exc": requests.exceptions.SSLError("bad cert")}, "TLS verification failed for https://opencti.example.com"),
        (
            {"exc": requests.exceptions.ConnectionError("refused")},
            "Unable to reach OpenCTI at https://opencti.example.com",
        ),
        ({"status_code": 404, "text": "Not Found"}, "OpenCTI returned an HTTP error (status 404): Not Found"),
        # No version check in the validator, but the error is still described
        ({"status_code": 400, "json": INCOMPATIBLE_BODY}, "Incompatible OpenCTI version"),
    ],
)
def test_validate_failure(make_validator, requests_mock, response, expected):
    requests_mock.post(GRAPHQL_URL, **response)
    validator = make_validator()

    assert validator.validate() is False
    message = validator.error.call_args.args[0]
    assert message.startswith(f"Error while validating the OpenCTI account: {expected}")
    assert TOKEN not in message
    validator.log.assert_called_once_with(message, level="error")


def test_validate_invalid_configuration(make_validator, requests_mock):
    validator = make_validator(ca_certificate="garbage")
    assert validator.validate() is False
    assert "Invalid module configuration" in validator.error.call_args.args[0]
    assert requests_mock.call_count == 0


def test_validate_unexpected_error(make_validator, requests_mock):
    requests_mock.post(GRAPHQL_URL, json={"data": None})  # pycti fails to process the answer
    validator = make_validator()
    assert validator.validate() is False
    assert "Unexpected error" in validator.error.call_args.args[0]


def test_validate_warns_when_tls_verification_disabled(make_validator, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("markingDefinitions", []))
    validator = make_validator(verify_certificate=False)
    assert validator.validate() is True
    validator.log.assert_any_call("TLS certificate verification of the OpenCTI platform is disabled", level="warning")


def test_validate_refuses_http_url(make_validator, requests_mock):
    validator = make_validator(base_url="http://opencti.example.com")

    assert validator.validate() is False
    assert requests_mock.call_count == 0  # the token never leaves the process
    message = validator.error.call_args.args[0]
    assert "Invalid module configuration: The base URL must be an HTTPS URL" in message
    assert TOKEN not in message


@pytest.mark.parametrize("suffix", ["\n", "\r\n"])
def test_validate_strips_the_token(make_validator, requests_mock, suffix):
    requests_mock.post(GRAPHQL_URL, json=connection("markingDefinitions", []))
    validator = make_validator(api_token=TOKEN + suffix)
    assert validator.validate() is True
    assert requests_mock.last_request.headers["Authorization"] == f"Bearer {TOKEN}"


def test_validate_never_echoes_a_token_rejected_by_requests(make_validator, requests_mock):
    validator = make_validator(api_token="fake\ntoken")
    assert validator.validate() is False
    message = validator.error.call_args.args[0]
    assert message == (
        "Error while validating the OpenCTI account: "
        "Invalid request or answer from OpenCTI at https://opencti.example.com (InvalidHeader)"
    )
    assert all("fake" not in str(call) for call in validator.log.call_args_list)
    assert requests_mock.call_count == 0
