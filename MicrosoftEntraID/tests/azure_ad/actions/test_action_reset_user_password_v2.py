from unittest.mock import AsyncMock, patch

import pytest
from kiota_abstractions.base_request_configuration import RequestConfiguration

from microsoft_entra_id_modules.azure_ad.actions import action_reset_user_password_v2
from microsoft_entra_id_modules.azure_ad.actions.action_reset_user_password_v2 import ResetUserPasswordActionV2
from tests.azure_ad.actions.helpers import configured_action, graph_client_mock


@pytest.fixture
def action() -> ResetUserPasswordActionV2:
    return configured_action(ResetUserPasswordActionV2)


@pytest.fixture
def patch_user(action) -> AsyncMock:
    client = graph_client_mock(action)
    client.users.by_user_id.return_value.patch = AsyncMock(return_value=None)
    return client.users.by_user_id.return_value.patch


@pytest.mark.parametrize(
    "arguments, expected_user, expected_force_with_mfa",
    [
        ({"userPrincipalName": "test@test.test"}, "test@test.test", None),
        ({"id": "testUserId", "userPrincipalName": "testUserPrincipalName"}, "testUserId", None),
        (
            {"userPrincipalName": "test@test.test", "forceChangePasswordNextSignInWithMfa": True},
            "test@test.test",
            True,
        ),
    ],
)
@pytest.mark.asyncio
async def test_reset_user_password_v2_patches_the_password_profile(
    action, patch_user, arguments, expected_user, expected_force_with_mfa
):
    result = await action.run({**arguments, "userNewPassword": "test_password"})

    assert result == {"newPassword": "test_password"}
    action.client.users.by_user_id.assert_called_once_with(expected_user)
    patch_user.assert_awaited_once()
    kwargs = patch_user.call_args.kwargs
    assert isinstance(kwargs["request_configuration"], RequestConfiguration)
    password_profile = kwargs["body"].password_profile
    assert password_profile.password == "test_password"
    assert password_profile.force_change_password_next_sign_in is True
    assert password_profile.force_change_password_next_sign_in_with_mfa is expected_force_with_mfa


@pytest.mark.parametrize("new_password", [None, "", " "])
@pytest.mark.asyncio
async def test_reset_user_password_v2_generates_a_password_when_none_is_given(action, patch_user, new_password):
    arguments = {"userPrincipalName": "test@test.test"}
    if new_password is not None:
        arguments["userNewPassword"] = new_password

    with patch.object(action_reset_user_password_v2, "generate_password", return_value="generated") as generate:
        result = await action.run(arguments)

    generate.assert_called_once_with()
    assert result == {"newPassword": "generated"}
    assert patch_user.call_args.kwargs["body"].password_profile.password == "generated"


@pytest.mark.parametrize(
    "arguments",
    [
        {"userNewPassword": "test_password"},
        {"userNewPassword": "test_password", "userPrincipalName": " "},
        {"userNewPassword": "test_password", "id": ""},
    ],
)
@pytest.mark.asyncio
async def test_reset_user_password_v2_requires_a_user_identifier(action, arguments):
    with pytest.raises(ValueError):
        await action.run(arguments)


@pytest.mark.asyncio
async def test_reset_user_password_v2_propagates_graph_error(action, patch_user):
    patch_user.side_effect = RuntimeError("Graph says 403")

    with pytest.raises(RuntimeError, match="403"):
        await action.run({"userPrincipalName": "test@test.test", "userNewPassword": "test_password"})


def test_reset_user_password_v2_client_authenticates_as_the_application(action):
    with patch.object(action_reset_user_password_v2, "create_graph_client") as create_graph_client:
        create_graph_client.return_value = ("credentials", "client")

        assert action.client == "client"

    create_graph_client.assert_called_once_with(
        tenant_id="azefazefazegazetazeytazeyaze",
        client_id="e139c076-122f-4c2e-9d0d-azefazegazeg",
        client_secret="client_secret",
    )
