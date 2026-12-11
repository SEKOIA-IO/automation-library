import json
from unittest.mock import AsyncMock, patch

import pytest
import requests

from microsoft_entra_id_modules.azure_ad.actions.action_get_user_authentication_methods import (
    GetUserAuthenticationMethodsAction,
)
from tests.azure_ad.actions.helpers import configured_action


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
