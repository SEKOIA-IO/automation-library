from unittest.mock import patch

import pytest
import requests

from opencti_modules.action_get_attack_pattern import GetAttackPatternByMitreId
from opencti_modules.action_get_entity import GetEntityByNameOrAlias
from opencti_modules.action_list_indicators import ListIndicators
from opencti_modules.action_list_marking_definitions import ListMarkingDefinitions
from opencti_modules.action_list_reports import ListReports
from opencti_modules.action_observables import GetObservableExactMatch, SearchObservables
from opencti_modules.base import OpenCTIAction, describe_error
from tests.conftest import GRAPHQL_URL, INCOMPATIBLE_BODY, TOKEN, connection, graphql_error

ACTIONS = [
    (ListIndicators, {}),
    (ListReports, {}),
    (GetAttackPatternByMitreId, {"mitre_id": "T1059.001"}),
    (GetEntityByNameOrAlias, {"name": "Example Group"}),
    (ListMarkingDefinitions, {}),
    (GetObservableExactMatch, {"value": "198.51.100.7"}),
    (SearchObservables, {"search": "198.51.100.7"}),
]
ACTION_IDS = [action_class.__name__ for action_class, _ in ACTIONS]


def run_failing(make_action, action_class, arguments, **configuration):
    action = make_action(action_class, **configuration)
    assert action.run(arguments) is None
    action.error.assert_called_once()
    message = action.error.call_args.args[0]
    assert TOKEN not in message
    return message


@pytest.mark.parametrize(("action_class", "arguments"), ACTIONS, ids=ACTION_IDS)
class TestErrorMapping:
    def test_auth_required_http_200(self, make_action, requests_mock, action_class, arguments):
        requests_mock.post(GRAPHQL_URL, json=graphql_error("AUTH_REQUIRED", "You must be logged in to do this.", 401))
        message = run_failing(make_action, action_class, arguments)
        assert message == (
            "Authentication to OpenCTI failed: check the API token and that the user's role allows API token usage"
        )

    def test_forbidden_access(self, make_action, requests_mock, action_class, arguments):
        requests_mock.post(GRAPHQL_URL, json=graphql_error("FORBIDDEN_ACCESS", "You are not allowed to do this.", 403))
        message = run_failing(make_action, action_class, arguments)
        assert message.startswith("The OpenCTI user is not allowed to perform this request")

    def test_functional_error(self, make_action, requests_mock, action_class, arguments):
        requests_mock.post(GRAPHQL_URL, json=graphql_error("FUNCTIONAL_ERROR", "incorrect filter keys: foo"))
        message = run_failing(make_action, action_class, arguments)
        assert message == "OpenCTI API error FUNCTIONAL_ERROR: incorrect filter keys: foo"

    def test_incompatible_server_http_400(self, make_action, requests_mock, action_class, arguments):
        requests_mock.post(GRAPHQL_URL, status_code=400, json=INCOMPATIBLE_BODY)
        message = run_failing(make_action, action_class, arguments)
        assert message == (
            "Incompatible OpenCTI version: this integration requires OpenCTI 6.6 or later. "
            'The server rejected the query: Unknown argument "toStix" on field "Query.indicators".'
        )

    def test_incompatible_server_http_200(self, make_action, requests_mock, action_class, arguments):
        requests_mock.post(GRAPHQL_URL, json=INCOMPATIBLE_BODY)
        message = run_failing(make_action, action_class, arguments)
        assert message.startswith("Incompatible OpenCTI version: this integration requires OpenCTI 6.6 or later.")

    def test_http_500(self, make_action, requests_mock, action_class, arguments):
        requests_mock.post(GRAPHQL_URL, status_code=500, text="<html>Internal Server Error</html>")
        message = run_failing(make_action, action_class, arguments)
        assert message == "OpenCTI returned an HTTP error (status 500): <html>Internal Server Error</html>"

    def test_http_401_from_proxy(self, make_action, requests_mock, action_class, arguments):
        requests_mock.post(GRAPHQL_URL, status_code=401, text="Unauthorized")
        message = run_failing(make_action, action_class, arguments)
        assert message == "OpenCTI returned an HTTP error (status 401): Unauthorized"

    def test_connection_error(self, make_action, requests_mock, action_class, arguments):
        requests_mock.post(GRAPHQL_URL, exc=requests.exceptions.ConnectionError("refused"))
        message = run_failing(make_action, action_class, arguments)
        assert message == "Unable to reach OpenCTI at https://opencti.example.com: refused"

    def test_ssl_error(self, make_action, requests_mock, action_class, arguments):
        requests_mock.post(GRAPHQL_URL, exc=requests.exceptions.SSLError("CERTIFICATE_VERIFY_FAILED"))
        message = run_failing(make_action, action_class, arguments)
        assert message == (
            "TLS verification failed for https://opencti.example.com: check verify_certificate / ca_certificate"
        )

    def test_invalid_configuration(self, make_action, requests_mock, action_class, arguments):
        message = run_failing(make_action, action_class, arguments, ca_certificate="not a certificate")
        assert message.startswith("Invalid module configuration: The CA certificate must be PEM-encoded")
        assert requests_mock.call_count == 0


def test_http_error_text_is_truncated(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, status_code=502, text="x" * 2000)
    message = run_failing(make_action, ListMarkingDefinitions, {})
    assert message == "OpenCTI returned an HTTP error (status 502): " + "x" * 500


def test_timeout(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, exc=requests.exceptions.ReadTimeout("read timed out"))
    message = run_failing(make_action, ListMarkingDefinitions, {})
    assert message == "Unable to reach OpenCTI at https://opencti.example.com: read timed out"


def test_constructor_error_is_a_configuration_error(make_action):
    with patch("opencti_modules.client.OpenCTIApiClient", side_effect=ValueError("A TOKEN must be set")):
        message = run_failing(make_action, ListMarkingDefinitions, {})
    assert message == "Invalid module configuration: A TOKEN must be set"


def test_unexpected_exception_is_raised(make_action):
    action = make_action(ListMarkingDefinitions)
    with patch.object(ListMarkingDefinitions, "run_action", side_effect=KeyError("boom")):
        with pytest.raises(KeyError):
            action.run({})


@pytest.mark.parametrize(
    ("message"),
    [
        'Cannot query field "x_opencti_main_observable_type" on type "Indicator".',
        'Unknown type "FilterGroup".',
        'Value "foo" does not exist in "IndicatorsOrdering" enum. Unknown enum value',
        'Field "foo" is not defined by type "FilterGroup".',
    ],
)
def test_incompatible_messages(message):
    exc = ValueError({"name": "BAD_USER_INPUT", "error_message": message})
    assert describe_error(exc, "u").startswith("Incompatible OpenCTI version")


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (ValueError('{"errors": [{"message": "Bad", "name": "AUTH_FAILURE"}]}'), "Authentication to OpenCTI failed"),
        (ValueError('{"errors": []}'), "OpenCTI returned an HTTP error"),
        (ValueError("[1, 2]"), "OpenCTI returned an HTTP error"),
        (ValueError('{"errors": ["oops"]}'), "OpenCTI returned an HTTP error"),
        (
            ValueError('{"errors": [{"message": "Parse", "extensions": {"code": "GRAPHQL_PARSE_FAILED"}}]}'),
            "Incompatible OpenCTI version",
        ),
    ],
)
def test_describe_error_parses_non_200_bodies(exc, expected):
    assert describe_error(exc, "u").startswith(expected)


def test_describe_error_unknown():
    assert describe_error(ValueError(), "u") is None
    assert describe_error(RuntimeError("x"), "u") is None


def test_base_action_requires_run_action(make_action):
    class Dummy(OpenCTIAction):
        pass

    with pytest.raises(NotImplementedError):
        make_action(Dummy).run_action({})


def test_url_unknown_when_configuration_is_missing(symphony_storage):
    from opencti_modules import OpenCTIModule

    action = ListMarkingDefinitions(module=OpenCTIModule(), data_path=symphony_storage)
    assert action._url == "<unknown url>"


# ---------------------------------------------------------------- Token never echoed, status kept


@pytest.mark.parametrize("suffix", ["\n", "\r\n", " "])
def test_token_with_trailing_whitespace_is_stripped(make_action, requests_mock, suffix):
    requests_mock.post(GRAPHQL_URL, json=connection("markingDefinitions", []))
    action = make_action(ListMarkingDefinitions, api_token=TOKEN + suffix)
    assert action.run({}) is not None
    action.error.assert_not_called()
    assert requests_mock.last_request.headers["Authorization"] == f"Bearer {TOKEN}"


def test_token_rejected_by_requests_is_not_echoed(make_action, requests_mock):
    # A line break inside the token cannot be stripped: requests refuses the header and quotes it in its error
    token = "fake\ntoken"
    action = make_action(ListMarkingDefinitions, api_token=token)
    assert action.run({}) is None
    message = action.error.call_args.args[0]
    assert message == "Invalid request or answer from OpenCTI at https://opencti.example.com (InvalidHeader)"
    assert "fake" not in message and "token" not in message
    assert all("fake" not in str(call) for call in action.log.call_args_list)
    assert requests_mock.call_count == 0


@pytest.mark.parametrize(
    "exc",
    [
        requests.exceptions.InvalidHeader(f"Invalid return character in header value: 'Bearer {TOKEN}\\n'"),
        requests.exceptions.InvalidURL(f"Invalid URL with Bearer {TOKEN}"),
        requests.exceptions.ChunkedEncodingError(f"broken {TOKEN}"),
    ],
)
def test_request_exceptions_text_is_not_echoed(exc):
    message = describe_error(exc, "https://opencti.example.com")
    assert message == f"Invalid request or answer from OpenCTI at https://opencti.example.com ({type(exc).__name__})"
    assert TOKEN not in message


def test_non_json_answer(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, status_code=200, text="<html>Please log in</html>")
    message = run_failing(make_action, ListMarkingDefinitions, {})
    assert message == (
        "OpenCTI at https://opencti.example.com returned an answer that is not JSON (e.g. a proxy page): "
        "check the base URL"
    )


@pytest.mark.parametrize("status", [413, 429, 503])
def test_http_error_with_empty_body_keeps_the_status(make_action, requests_mock, status):
    requests_mock.post(GRAPHQL_URL, status_code=status, text="")
    message = run_failing(make_action, ListMarkingDefinitions, {})
    assert message == f"OpenCTI returned an HTTP error (status {status}): "


def test_graphql_body_of_a_non_200_is_still_parsed(make_action, requests_mock):
    requests_mock.post(
        GRAPHQL_URL, status_code=401, json=graphql_error("AUTH_REQUIRED", "You must be logged in.", 401)
    )
    message = run_failing(make_action, ListMarkingDefinitions, {})
    assert message.startswith("Authentication to OpenCTI failed")
