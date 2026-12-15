import json
from unittest.mock import AsyncMock, patch

import pytest
import requests
from msgraph import GraphServiceClient

from microsoft_entra_id_modules.azure_ad.actions.action_get_user import GetUserAction
from tests.azure_ad.actions.helpers import CustomRequestAdapter, configured_action


@pytest.mark.asyncio
async def test_get_user():
    action = configured_action(GetUserAction)
    expected_user = {
        "id": "testUserId",
        "accountEnabled": True,
        "city": None,
        "companyName": None,
        "country": None,
        "createdDateTime": "2022-02-01T15:44:02Z",
        "creationType": None,
        "deletedDateTime": None,
        "department": None,
        "displayName": "Jean Test",
        "jobTitle": None,
        "lastPasswordChangeDateTime": "2022-02-04T14:08:49Z",
        "mail": None,
        "mobilePhone": None,
        "assignedLicenses": [{"disabledPlans": [], "skuId": "b05e124f-c7cc-45a0-a6aa-8cf78c946968"}],
        "identities": [
            {
                "signInType": "userPrincipalName",
                "issuer": "test.onmicrosoft.com",
                "issuerAssignedId": "test@test.test",
            }
        ],
        "userPrincipalName": "test@test.test",
    }

    response = requests.Response()
    response._content = json.dumps(expected_user).encode("utf-8")
    response.status_code = 200

    async_mock = AsyncMock(return_value=response)
    with patch.object(
        GetUserAction,
        "query_get_user",
        side_effect=async_mock,
    ):
        results = await action.run({"userPrincipalName": "test@test.test"})

        assert results == expected_user


@pytest.mark.asyncio
async def test_get_user_1():
    action = configured_action(GetUserAction)
    expected_user = {
        "id": "testUserId",
        "accountEnabled": True,
        "city": None,
        "companyName": None,
        "country": None,
        "createdDateTime": "2022-02-01T15:44:02Z",
        "creationType": None,
        "deletedDateTime": None,
        "department": None,
        "displayName": "Jean Test",
        "jobTitle": None,
        "lastPasswordChangeDateTime": "2022-02-04T14:08:49Z",
        "mail": None,
        "mobilePhone": None,
        "assignedLicenses": [{"disabledPlans": [], "skuId": "b05e124f-c7cc-45a0-a6aa-8cf78c946968"}],
        "identities": [
            {
                "signInType": "userPrincipalName",
                "issuer": "test.onmicrosoft.com",
                "issuerAssignedId": "test@test.test",
            }
        ],
        "userPrincipalName": "test@test.test",
    }

    response = requests.Response()
    response._content = json.dumps(expected_user).encode("utf-8")
    response.status_code = 200

    mocked_adapter = CustomRequestAdapter(send_async=response)
    graph_client = GraphServiceClient(request_adapter=mocked_adapter)
    action._client = graph_client

    results = await action.run({"userPrincipalName": "test@test.test"})
    assert results == expected_user


SELECTED_FIELDS = [
    "id",
    "accountEnabled",
    "assignedLicenses",
    "city",
    "companyName",
    "country",
    "createdDateTime",
    "creationType",
    "deletedDateTime",
    "department",
    "displayName",
    "identities",
    "jobTitle",
    "lastPasswordChangeDateTime",
    "mail",
    "mobilePhone",
    "userPrincipalName",
]


@pytest.mark.parametrize(
    "arguments, expected_user_param",
    [({"id": "testUserId"}, "testUserId"), ({"userPrincipalName": "test@test.test"}, "test@test.test")],
)
@pytest.mark.asyncio
async def test_get_user_selects_the_fields_of_the_results_model(arguments, expected_user_param):
    action = configured_action(GetUserAction)
    response = requests.Response()
    response._content = b"{}"
    response.status_code = 200

    with patch.object(GetUserAction, "query_get_user", AsyncMock(return_value=response)) as query:
        await action.run(arguments)

    user_param, request_configuration = query.call_args.args
    assert user_param == expected_user_param
    assert request_configuration.query_parameters.select == SELECTED_FIELDS
