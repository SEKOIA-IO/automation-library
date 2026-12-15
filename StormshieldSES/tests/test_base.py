import pytest
from unittest.mock import MagicMock, patch

from requests import RequestException
from tenacity import wait_none

from stormshield_module.endpoint_actions import EndpointAgentIsolationAction


def test_base_get_headers(symphony_storage):
    module_configuration = {
        "api_token": "token",
        "url": "https://stormshield-api-example.eu/",
    }
    action = EndpointAgentIsolationAction(data_path=symphony_storage)
    action.module.configuration = module_configuration
    header = action.get_headers()
    assert header == {"Authorization": "Bearer token"}


def test_base_normal_get_url(symphony_storage):
    module_configuration = {
        "api_token": "token",
        "url": "https://stormshield-api-example.eu/",
    }
    action = EndpointAgentIsolationAction(data_path=symphony_storage)
    action.module.configuration = module_configuration
    url = action.get_url({"id": "foo"})
    assert url == "https://stormshield-api-example.eu/rest/api/v1/agents/foo/tasks/network-isolation"


def test_base_query_param_get_url(symphony_storage):
    module_configuration = {
        "api_token": "token",
        "url": "https://stormshield-api-example.eu/",
    }
    action = EndpointAgentIsolationAction(data_path=symphony_storage)
    action.module.configuration = module_configuration
    action.query_parameters = ["param1", "param2"]
    url = action.get_url({"id": "foo", "param1": "value1", "param2": "value2"})
    assert (
        url
        == "https://stormshield-api-example.eu/rest/api/v1/agents/foo/tasks/network-isolation?param1=value1&param2=value2"
    )


def test_treat_failed_response_authentication_failed_401(symphony_storage):
    action = EndpointAgentIsolationAction(data_path=symphony_storage)
    response = MagicMock()
    response.status_code = 401

    with pytest.raises(Exception) as excinfo:
        action.treat_failed_response(response)

    assert str(excinfo.value) == f"Error : Authentication failed: Invalid API key provided."


def test_treat_failed_response_authentication_failed_500(symphony_storage):
    action = EndpointAgentIsolationAction(data_path=symphony_storage)
    response = MagicMock()
    response.status_code = 500

    with pytest.raises(Exception) as excinfo:
        action.treat_failed_response(response)

    assert str(excinfo.value) == f"Error : Internal server error: Rate limit exceeded."


def test_get_body(symphony_storage):
    module_configuration = {
        "api_token": "token",
        "url": "https://stormshield-api-example.eu/",
    }
    action = EndpointAgentIsolationAction(data_path=symphony_storage)
    action.module.configuration = module_configuration
    url = action.get_body({"id": "foo", "forceServerIsolation": True, "comment": "test"})
    assert url == {"id": "foo", "forceServerIsolation": "true", "comment": "test"}

    # Test with dict parameter
    url = action.get_body({"id": "foo", "dictparam": {"forceServerIsolation": True, "comment": "test"}})
    assert url == {"id": "foo", "dictparam": {"forceServerIsolation": "true", "comment": "test"}}


def test_run_logs_the_error_when_retries_are_exhausted(symphony_storage):
    action = EndpointAgentIsolationAction(data_path=symphony_storage)
    action.module.configuration = {"api_token": "token", "url": "https://stormshield-api-example.eu/"}
    action.log = MagicMock()

    with (
        patch.object(action, "_wait_param", return_value=wait_none()),
        patch.object(action, "get_response", side_effect=RequestException("connection reset")),
    ):
        assert action.run({"id": "foo"}) is None

    action.log.assert_called_once()
    assert action.log.call_args.kwargs["level"] == "error"
    assert action.log.call_args.kwargs["underlying_error"] == "connection reset"
