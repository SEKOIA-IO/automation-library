from unittest.mock import AsyncMock, patch

import pytest
import requests

from microsoft_entra_id_modules.azure_ad.actions.action_delete_app import DeleteApplicationAction
from tests.azure_ad.actions.helpers import configured_action


@pytest.mark.asyncio
async def test_delete_app():
    action = configured_action(DeleteApplicationAction)

    response = requests.Response()
    response._content = b"{}"
    response.status_code = 200

    async_mock = AsyncMock(return_value=response)
    with patch.object(
        DeleteApplicationAction,
        "query_delete_app",
        side_effect=async_mock,
    ):
        results = await action.run({"id": "1986123896DGAZ12938"})

        assert results is None
