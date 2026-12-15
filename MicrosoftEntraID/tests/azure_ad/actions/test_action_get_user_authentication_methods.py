import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import requests

from microsoft_entra_id_modules.azure_ad.actions.action_get_user_authentication_methods import (
    GetUserAuthenticationMethodsAction,
)
from tests.azure_ad.actions.helpers import configured_action, graph_client_mock


@pytest.mark.asyncio
async def test_get_user_authentication_methods():
    action = configured_action(GetUserAuthenticationMethodsAction)

    expected = {
        "@odata.context": "https://graph.microsoft.com/v1.0/$metadata#reports/authenticationMethods/userRegistrationDetails",
        "value": [
            {
                "id": "testUserId",
                "userPrincipalName": "test@test.test",
                "userDisplayName": "Jean Test",
                "isSsprRegistered": True,
                "isSsprEnabled": False,
                "isSsprCapable": False,
                "isMfaRegistered": True,
                "isMfaCapable": True,
                "isPasswordlessCapable": False,
                "methodsRegistered": ["mobilePhone", "windowsHelloForBusiness"],
                "defaultMfaMethod": "mobilePhone",
            }
        ],
    }
    value_expected = [
        {
            "id": "testUserId",
            "userPrincipalName": "test@test.test",
            "userDisplayName": "Jean Test",
            "isSsprRegistered": True,
            "isSsprEnabled": False,
            "isSsprCapable": False,
            "isMfaRegistered": True,
            "isMfaCapable": True,
            "isPasswordlessCapable": False,
            "methodsRegistered": ["mobilePhone", "windowsHelloForBusiness"],
            "defaultMfaMethod": "mobilePhone",
        }
    ]

    final_value_expected = {"authenticationResults": value_expected}

    response = requests.Response()
    response._content = json.dumps(expected).encode("utf-8")
    response.status_code = 200

    async_mock = AsyncMock(return_value=response)
    with patch.object(
        GetUserAuthenticationMethodsAction,
        "query_user_auth_methods",
        side_effect=async_mock,
    ):
        results = await action.run({"userPrincipalName": "test@test.test"})

        assert results == final_value_expected


@pytest.mark.parametrize(
    "arguments, expected_filter",
    [
        ({"userPrincipalName": "test@test.test"}, "userPrincipalName eq 'test@test.test'"),
        ({}, None),
    ],
)
@pytest.mark.asyncio
async def test_get_user_authentication_methods_filters_on_the_user(arguments, expected_filter):
    action = configured_action(GetUserAuthenticationMethodsAction)
    response = MagicMock()
    response.json.return_value = {"value": []}

    with patch.object(GetUserAuthenticationMethodsAction, "query_user_auth_methods", return_value=response) as query:
        assert await action.run(arguments) == {"authenticationResults": []}

    query_parameters = query.call_args.args[0].query_parameters
    assert (query_parameters.filter if query_parameters else None) == expected_filter


@pytest.mark.asyncio
async def test_query_user_auth_methods_lists_the_registration_details():
    action = configured_action(GetUserAuthenticationMethodsAction)
    client = graph_client_mock(action)
    details = client.reports.authentication_methods.user_registration_details
    details.get = AsyncMock(return_value="response")

    assert await action.query_user_auth_methods("configuration") == "response"
    details.get.assert_awaited_once_with(request_configuration="configuration")
