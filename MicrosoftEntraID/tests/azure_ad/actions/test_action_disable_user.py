from unittest.mock import AsyncMock, patch

import pytest
import requests

from microsoft_entra_id_modules.azure_ad.actions.action_disable_user import DisableUserAction
from tests.azure_ad.actions.helpers import configured_action


@pytest.mark.asyncio
async def test_disable_user():
    action = configured_action(DisableUserAction)

    response = requests.Response()
    response._content = b'{"accountEnabled": False}'
    response.status_code = 204

    async_mock = AsyncMock(return_value=response)
    with patch.object(
        DisableUserAction,
        "query_disable_user",
        side_effect=async_mock,
    ):
        results = await action.run({"userPrincipalName": "test@test.test"})

        assert results is None
