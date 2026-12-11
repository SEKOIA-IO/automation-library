from unittest.mock import AsyncMock, MagicMock

import pytest
from kiota_abstractions.base_request_configuration import RequestConfiguration

from microsoft_entra_id_modules.azure_ad.actions.action_reset_user_password_v2 import ResetUserPasswordActionV2
from tests.azure_ad.actions.helpers import configured_action


@pytest.mark.asyncio
async def test_reset_user_password_v2_success_upn_builds_body_and_calls_patch():
    action = configured_action(ResetUserPasswordActionV2)

    patch_mock = AsyncMock(return_value=None)

    by_user_id_obj = MagicMock()
    by_user_id_obj.patch = patch_mock

    users_obj = MagicMock()
    users_obj.by_user_id.return_value = by_user_id_obj

    client_mock = MagicMock()
    client_mock.users = users_obj

    action.__dict__["client"] = client_mock

    await action.run({"userPrincipalName": "test@test.test", "userNewPassword": "test_password"})

    users_obj.by_user_id.assert_called_once_with("test@test.test")
    patch_mock.assert_awaited_once()

    kwargs = patch_mock.call_args.kwargs
    assert "body" in kwargs
    assert "request_configuration" in kwargs
    assert isinstance(kwargs["request_configuration"], RequestConfiguration)

    body = kwargs["body"]
    assert body.password_profile.password == "test_password"
    assert body.password_profile.force_change_password_next_sign_in is True


@pytest.mark.asyncio
async def test_reset_user_password_v2_success_prefers_id_over_upn():
    action = configured_action(ResetUserPasswordActionV2)

    patch_mock = AsyncMock(return_value=None)

    by_user_id_obj = MagicMock()
    by_user_id_obj.patch = patch_mock

    users_obj = MagicMock()
    users_obj.by_user_id.return_value = by_user_id_obj

    client_mock = MagicMock()
    client_mock.users = users_obj

    action.__dict__["client"] = client_mock

    result = await action.run(
        {
            "id": "testUserId",
            "userPrincipalName": "testUserPrincipalName",
            "userNewPassword": "test_password",
        }
    )

    users_obj.by_user_id.assert_called_once_with("testUserId")
    patch_mock.assert_awaited_once()

    assert result["newPassword"] == "test_password"


@pytest.mark.asyncio
async def test_reset_user_password_v2_missing_password_should_not_raise_error():
    action = configured_action(ResetUserPasswordActionV2)

    patch_mock = AsyncMock(return_value=None)

    by_user_id_obj = MagicMock()
    by_user_id_obj.patch = patch_mock

    users_obj = MagicMock()
    users_obj.by_user_id.return_value = by_user_id_obj

    client_mock = MagicMock()
    client_mock.users = users_obj

    action.__dict__["client"] = client_mock

    result = await action.run({"userPrincipalName": "test@test.test"})

    users_obj.by_user_id.assert_called_once_with("test@test.test")
    patch_mock.assert_awaited_once()

    assert result["newPassword"] != ""


@pytest.mark.asyncio
async def test_reset_user_password_v2_missing_user_identifier_raises_1():
    action = configured_action(ResetUserPasswordActionV2)

    with pytest.raises(ValueError):
        await action.run({"userNewPassword": "test_password"})


@pytest.mark.asyncio
async def test_reset_user_password_v2_missing_user_identifier_raises():
    action = configured_action(ResetUserPasswordActionV2)

    patch_mock = AsyncMock(return_value=None)

    by_user_id_obj = MagicMock()
    by_user_id_obj.patch = patch_mock

    users_obj = MagicMock()
    users_obj.by_user_id.return_value = by_user_id_obj

    client_mock = MagicMock()
    client_mock.users = users_obj

    action.__dict__["client"] = client_mock

    result = await action.run({"userNewPassword": " ", "userPrincipalName": "test@test.test"})
    users_obj.by_user_id.assert_called_once_with("test@test.test")
    patch_mock.assert_awaited_once()

    assert result["newPassword"] != ""


@pytest.mark.asyncio
async def test_reset_user_password_v2_empty_user_identifier_raises_1():
    action = configured_action(ResetUserPasswordActionV2)

    with pytest.raises(ValueError):
        await action.run({"userNewPassword": "test_password", "userPrincipalName": " "})


@pytest.mark.asyncio
async def test_reset_user_password_v2_empty_user_identifier_raises_2():
    action = configured_action(ResetUserPasswordActionV2)

    with pytest.raises(ValueError):
        await action.run({"userNewPassword": "test_password", "id": ""})


@pytest.mark.asyncio
async def test_reset_user_password_v2_propagates_graph_error():
    action = configured_action(ResetUserPasswordActionV2)

    patch_mock = AsyncMock(side_effect=RuntimeError("Graph says 403"))

    by_user_id_obj = MagicMock()
    by_user_id_obj.patch = patch_mock

    users_obj = MagicMock()
    users_obj.by_user_id.return_value = by_user_id_obj

    client_mock = MagicMock()
    client_mock.users = users_obj

    action.__dict__["client"] = client_mock

    with pytest.raises(RuntimeError, match="403"):
        await action.run({"userPrincipalName": "test@test.test", "userNewPassword": "test_password"})
