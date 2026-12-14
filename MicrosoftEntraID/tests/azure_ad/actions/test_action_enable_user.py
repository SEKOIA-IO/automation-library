from unittest.mock import AsyncMock, patch

import pytest
import requests

from microsoft_entra_id_modules.azure_ad.actions.action_enable_user import EnableUserAction
from tests.azure_ad.actions.helpers import configured_action, graph_client_mock


@pytest.mark.asyncio
async def test_enable_user():
    action = configured_action(EnableUserAction)

    response = requests.Response()
    response._content = b'{"accountEnabled": True}'
    response.status_code = 204

    async_mock = AsyncMock(return_value=response)
    with patch.object(
        EnableUserAction,
        "query_enable_user",
        side_effect=async_mock,
    ):
        results = await action.run({"userPrincipalName": "test@test.test"})

        assert results is None


@pytest.mark.asyncio
async def test_query_enable_user_patches_the_user():
    action = configured_action(EnableUserAction)
    client = graph_client_mock(action)
    client.users.by_user_id.return_value.patch = AsyncMock(return_value="response")

    assert await action.query_enable_user("user-id", "body", "configuration") == "response"
    client.users.by_user_id.assert_called_once_with("user-id")
    client.users.by_user_id.return_value.patch.assert_awaited_once_with(
        body="body", request_configuration="configuration"
    )
