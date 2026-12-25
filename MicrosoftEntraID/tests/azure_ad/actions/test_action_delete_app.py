from unittest.mock import AsyncMock, patch

import pytest
import requests

from microsoft_entra_id_modules.azure_ad.actions.action_delete_app import DeleteApplicationAction
from tests.azure_ad.actions.helpers import configured_action, graph_client_mock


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


@pytest.mark.asyncio
async def test_query_delete_app_deletes_the_application():
    action = configured_action(DeleteApplicationAction)
    client = graph_client_mock(action)
    client.applications.by_application_id.return_value.delete = AsyncMock(return_value="response")

    assert await action.query_delete_app("app-object-id", "configuration") == "response"
    client.applications.by_application_id.assert_called_once_with("app-object-id")
    client.applications.by_application_id.return_value.delete.assert_awaited_once_with(
        request_configuration="configuration"
    )
