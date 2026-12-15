import json
from unittest.mock import AsyncMock, patch

import pytest
import requests
from azure.core.exceptions import ClientAuthenticationError

from microsoft_entra_id_modules.azure_ad.actions import action_reset_user_password
from microsoft_entra_id_modules.azure_ad.actions.action_reset_user_password import ResetUserPasswordAction
from tests.azure_ad.actions.helpers import configured_action, graph_client_mock


@pytest.mark.asyncio
async def test_reset_user_password():
    action = configured_action(ResetUserPasswordAction)

    methods_response, reset_response = requests.Response(), requests.Response()
    expected_methods_response = {
        "@odata.context": "https://graph.microsoft.com/v1.0/$metadata#users('')/authentication/passwordMethods",
        "value": [{"id": "28c10230-6103-485e-b985-444c60001490", "password": "", "createdDateTime": ""}],
    }
    methods_response._content = json.dumps(expected_methods_response).encode("utf-8")
    methods_response.status_code = 200
    methods_async_mock = AsyncMock(return_value=methods_response)

    reset_response._content = b"{}"
    reset_response.status_code = 202

    reset_async_mock = AsyncMock(return_value=reset_response)
    with patch.object(
        ResetUserPasswordAction,
        "query_list_user_methods",
        side_effect=methods_async_mock,
    ):
        with patch.object(
            ResetUserPasswordAction,
            "query_reset_user_password",
            side_effect=reset_async_mock,
        ):
            results = await action.run({"userPrincipalName": "test@test.test", "userNewPassword": "test_password"})

            assert results is None


def test_client_uses_confidential_credential_when_client_secret_is_set():
    action = configured_action(ResetUserPasswordAction)

    with (
        patch.object(action_reset_user_password, "ConfidentialUsernamePasswordCredential") as confidential_credential,
        patch.object(action_reset_user_password, "UsernamePasswordCredential") as public_credential,
    ):
        assert action.client is not None

    confidential_credential.assert_called_once_with(
        tenant_id="azefazefazegazetazeytazeyaze",
        client_id="e139c076-122f-4c2e-9d0d-azefazegazeg",
        client_secret="client_secret",
        username="username",
        password="password",
    )
    public_credential.assert_not_called()


def test_client_falls_back_to_public_client_without_client_secret():
    action = configured_action(ResetUserPasswordAction)
    action.module.configuration = action.module.configuration.model_copy(update={"client_secret": ""})

    with (
        patch.object(action_reset_user_password, "ConfidentialUsernamePasswordCredential") as confidential_credential,
        patch.object(action_reset_user_password, "UsernamePasswordCredential") as public_credential,
    ):
        assert action.client is not None

    public_credential.assert_called_once()
    confidential_credential.assert_not_called()


@pytest.mark.asyncio
async def test_reset_user_password_reports_authentication_error():
    action = configured_action(ResetUserPasswordAction)
    authentication_error = ClientAuthenticationError(message="invalid_client: AADSTS50126: Invalid credentials.")

    with (
        patch.object(
            ResetUserPasswordAction,
            "query_list_user_methods",
            side_effect=authentication_error,
        ),
        patch.object(ResetUserPasswordAction, "query_reset_user_password") as reset_password,
    ):
        results = await action.run({"userPrincipalName": "test@test.test", "userNewPassword": "test_password"})

    assert results is None
    assert "Authentication of the delegated account failed" in action.error_message
    assert "AADSTS50126" in action.error_message
    reset_password.assert_not_called()


@pytest.mark.asyncio
async def test_reset_user_password_validation_message():
    action = configured_action(ResetUserPasswordAction)

    with pytest.raises(ValueError, match="'userNewPassword' and either 'id' or 'userPrincipalName' must be specified"):
        await action.run({"userPrincipalName": "test@test.test"})


@pytest.mark.asyncio
async def test_query_list_user_methods_lists_the_password_methods():
    action = configured_action(ResetUserPasswordAction)
    client = graph_client_mock(action)
    methods = client.users.by_user_id.return_value.authentication.password_methods
    methods.get = AsyncMock(return_value="response")

    assert await action.query_list_user_methods("user-id", "configuration") == "response"
    client.users.by_user_id.assert_called_once_with("user-id")
    methods.get.assert_awaited_once_with(request_configuration="configuration")


@pytest.mark.asyncio
async def test_query_reset_user_password_resets_the_password_method():
    action = configured_action(ResetUserPasswordAction)
    client = graph_client_mock(action)
    method = client.users.by_user_id.return_value.authentication.methods.by_authentication_method_id.return_value
    method.reset_password.post = AsyncMock(return_value="response")

    assert await action.query_reset_user_password("user-id", "method-id", "body", "configuration") == "response"
    client.users.by_user_id.return_value.authentication.methods.by_authentication_method_id.assert_called_once_with(
        "method-id"
    )
    method.reset_password.post.assert_awaited_once_with(body="body", request_configuration="configuration")
