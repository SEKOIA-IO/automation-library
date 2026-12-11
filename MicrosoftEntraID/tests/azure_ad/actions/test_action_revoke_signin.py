import json
from unittest.mock import AsyncMock, patch

import pytest
import requests

from microsoft_entra_id_modules.azure_ad.actions.action_revoke_signin import RevokeSignInsSessionsAction
from tests.azure_ad.actions.helpers import configured_action


@pytest.mark.asyncio
async def test_revoke_signins():
    action = configured_action(RevokeSignInsSessionsAction)

    expected = {"@odata.context": "https://graph.microsoft.com/v1.0/$metadata#Edm.Boolean", "value": True}
    response = requests.Response()
    response._content = json.dumps(expected).encode("utf-8")
    response.status_code = 200

    async_mock = AsyncMock(return_value=response)
    with patch.object(
        RevokeSignInsSessionsAction,
        "query_revoke_signin",
        side_effect=async_mock,
    ):
        results = await action.run({"userPrincipalName": "test@test.test"})

        assert results is None
