import pytest
import requests

from easyvista_modules.account_validator import EasyVistaAccountValidator
from easyvista_modules.action.action_view_requests_incidents_list import ViewRequestsIncidentsList


@pytest.fixture
def assets_url(api_url):
    return api_url.replace("/requests", "/assets")


@pytest.mark.parametrize("body", ["", "null", "[]", "42"])
def test_empty_or_non_object_response_invalidates_account(make_action, requests_mock, assets_url, body):
    requests_mock.get(assets_url, text=body)
    validator = make_action(EasyVistaAccountValidator)
    assert validator.validate() is False
    assert "empty or non-object response" in validator.error.call_args.args[0]


@pytest.mark.parametrize("cls", [ViewRequestsIncidentsList, EasyVistaAccountValidator])
@pytest.mark.parametrize(
    "config,expected",
    [
        ({"token": None}, "`token` is required when `use_token` is true"),
        ({"use_token": False}, "`username` and `password` are required when `use_token` is false"),
        ({"use_token": False, "username": "user"}, "`username` and `password` are required when `use_token` is false"),
        (
            {"use_token": False, "password": "password"},
            "`username` and `password` are required when `use_token` is false",
        ),
    ],
)
def test_conditional_credentials(make_action, requests_mock, cls, config, expected):
    action = make_action(cls, **config)
    if cls is EasyVistaAccountValidator:
        assert action.validate() is False
    else:
        assert action.run({}) is None
    action.error.assert_called_once_with(expected)
    assert not requests_mock.called


@pytest.mark.parametrize("status,valid", [(200, True), (401, False), (403, False), (404, False), (590, False)])
def test_account_validator(make_action, requests_mock, assets_url, status, valid):
    assets = requests_mock.get(
        assets_url, status_code=status, json={"records": []} if valid else {"error": "Unavailable"}
    )
    validator = make_action(EasyVistaAccountValidator)
    assert validator.validate() is valid
    assert requests_mock.call_count == 1
    assert assets.last_request.qs == {"max_rows": ["1"], "fields": ["asset_id"]}
    if valid:
        validator.error.assert_not_called()
    else:
        assert f"{status} on GET /api/v1/00001/assets" in validator.error.call_args.args[0]


@pytest.mark.parametrize(
    "mock_kwargs,expected",
    [
        (
            {"status_code": 401, "json": {"error": "Invalid Token"}},
            "EasyVista API error 401 on GET /api/v1/00001/assets",
        ),
        ({"exc": requests.ConnectionError("down")}, "EasyVista API unreachable: ConnectionError: down"),
    ],
)
def test_account_validator_logs_and_reports_errors(make_action, requests_mock, assets_url, mock_kwargs, expected):
    requests_mock.get(assets_url, **mock_kwargs)
    validator = make_action(EasyVistaAccountValidator)
    del validator.error  # the real error(), not the fixture mock

    assert validator.validate() is False
    assert expected in validator._error
    validator.log.assert_called_with(message=validator._error, level="error")


def test_account_validator_logs_success(make_action, requests_mock, assets_url):
    requests_mock.get(assets_url, json={"records": []})
    validator = make_action(EasyVistaAccountValidator)
    assert validator.validate() is True
    assert [call.kwargs["level"] for call in validator.log.call_args_list] == ["info", "info"]
