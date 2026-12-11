import json
from unittest.mock import AsyncMock, patch

import pytest
import requests

from microsoft_entra_id_modules.azure_ad.actions.action_get_signins import GetSignInsAction
from tests.azure_ad.actions.helpers import configured_action, graph_client_mock

SIGN_INS: list[dict] = [
    {
        "id": "1c60ed7c-be49-4e52-b7ff-20ec6df96800",
        "createdDateTime": "2022-07-05T10:26:13Z",
        "userDisplayName": "John Doe",
        "userPrincipalName": "test@gmail.com",
        "userId": "b7873f1b-547b-4605-ad9e-abc76e92f902",
        "appId": "747b0e83-6618-41b8-9062-e7d1783f1223",
        "appDisplayName": "Azure Portal",
        "ipAddress": "1.2.3.4",
        "ipAddressFromResourceProvider": None,
        "clientAppUsed": "Browser",
        "userAgent": "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:101.0) Gecko/20100101 Firefox/101.0",
        "correlationId": "2bf6255a-33a8-4869-9ad4-0d135f7c2739",
        "conditionalAccessStatus": "notApplied",
        "originalRequestId": "",
        "isInteractive": True,
        "tokenIssuerName": "",
        "tokenIssuerType": "AzureAD",
        "clientCredentialType": "none",
        "processingTimeInMilliseconds": 395,
        "riskDetail": "none",
        "riskLevelAggregated": "none",
        "riskLevelDuringSignIn": "none",
        "riskState": "none",
        "riskEventTypes_v2": [],
        "resourceDisplayName": "Windows Azure Service Management API",
        "resourceId": "4f3fbf67-c4cf-4127-9444-08b0d4f1417b",
        "resourceTenantId": "61b97b01-53be-4f0f-a054-3988c23668dc",
        "homeTenantId": "61b97b01-53be-4f0f-a054-3988c23668dc",
        "homeTenantName": "",
        "authenticationMethodsUsed": [],
        "authenticationRequirement": "singleFactorAuthentication",
        "signInIdentifier": "",
        "signInIdentifierType": None,
        "servicePrincipalName": None,
        "signInEventTypes": ["interactiveUser"],
        "servicePrincipalId": "",
        "federatedCredentialId": None,
        "userType": "member",
        "flaggedForReview": False,
        "isTenantRestricted": False,
        "autonomousSystemNumber": 207215,
        "crossTenantAccessType": "b2bCollaboration",
        "servicePrincipalCredentialKeyId": None,
        "servicePrincipalCredentialThumbprint": "",
        "uniqueTokenIdentifier": "MWM2MGVkN2MtYmU0OS00ZTUyLWI3ZmYtMjBlYzZkZjk2ODAw",
        "incomingTokenType": "none",
        "authenticationProtocol": "none",
        "resourceServicePrincipalId": "b90864b4-19a4-49c5-a02c-74ad57e2e5f5",
        "status": {
            "errorCode": 0,
            "failureReason": "Other.",
            "additionalDetails": None,
        },
        "deviceDetail": {
            "deviceId": "",
            "displayName": "",
            "operatingSystem": "Linux",
            "browser": "Firefox 101.0",
            "isCompliant": False,
            "isManaged": False,
            "trustType": "",
        },
        "location": {
            "city": "Paris",
            "state": "Paris",
            "countryOrRegion": "FR",
            "geoCoordinates": {
                "altitude": None,
                "latitude": 48.86023,
                "longitude": 2.34107,
            },
        },
        "appliedConditionalAccessPolicies": [],
        "authenticationContextClassReferences": [],
        "authenticationProcessingDetails": [{"key": "Root Key Type", "value": "Unknown"}],
        "networkLocationDetails": [],
        "authenticationDetails": [
            {
                "authenticationStepDateTime": "2022-07-05T10:26:13Z",
                "authenticationMethod": "Previously satisfied",
                "authenticationMethodDetail": None,
                "succeeded": True,
                "authenticationStepResultDetail": "First factor requirement satisfied by claim in the token",
                "authenticationStepRequirement": "",
            }
        ],
        "authenticationRequirementPolicies": [],
        "sessionLifetimePolicies": [],
        "privateLinkDetails": {
            "policyId": "",
            "policyName": "",
            "resourceId": "",
            "policyTenantId": "",
        },
    },
    {
        "id": "fb013d56-f4a7-4df2-93a4-83869bfb4d00",
        "createdDateTime": "2022-07-04T15:44:18Z",
        "userDisplayName": "John Doe",
        "userPrincipalName": "test@gmail.com",
        "userId": "b7873f1b-547b-4605-ad9e-abc76e92f902",
        "appId": "747b0e83-6618-41b8-9062-e7d1783f1223",
        "appDisplayName": "Azure Portal",
        "ipAddress": "5.6.7.8",
        "ipAddressFromResourceProvider": None,
        "clientAppUsed": "Browser",
        "userAgent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/103.0.0.0 Safari/537.36",  # noqa: E501
        "correlationId": "b93a3a34-31ae-4c00-a757-e59b5d2adc54",
        "conditionalAccessStatus": "notApplied",
        "originalRequestId": "",
        "isInteractive": True,
        "tokenIssuerName": "",
        "tokenIssuerType": "AzureAD",
        "clientCredentialType": "none",
        "processingTimeInMilliseconds": 326,
        "riskDetail": "none",
        "riskLevelAggregated": "none",
        "riskLevelDuringSignIn": "none",
        "riskState": "none",
        "riskEventTypes_v2": [],
        "resourceDisplayName": "Windows Azure Service Management API",
        "resourceId": "4f3fbf67-c4cf-4127-9444-08b0d4f1417b",
        "resourceTenantId": "61b97b01-53be-4f0f-a054-3988c23668dc",
        "homeTenantId": "61b97b01-53be-4f0f-a054-3988c23668dc",
        "homeTenantName": "",
        "authenticationMethodsUsed": [],
        "authenticationRequirement": "singleFactorAuthentication",
        "signInIdentifier": "",
        "signInIdentifierType": None,
        "servicePrincipalName": None,
        "signInEventTypes": ["interactiveUser"],
        "servicePrincipalId": "",
        "federatedCredentialId": None,
        "userType": "member",
        "flaggedForReview": False,
        "isTenantRestricted": False,
        "autonomousSystemNumber": 15557,
        "crossTenantAccessType": "b2bCollaboration",
        "servicePrincipalCredentialKeyId": None,
        "servicePrincipalCredentialThumbprint": "",
        "uniqueTokenIdentifier": "ZmIwMTNkNTYtZjRhNy00ZGYyLTkzYTQtODM4NjliZmI0ZDAw",
        "incomingTokenType": "none",
        "authenticationProtocol": "none",
        "resourceServicePrincipalId": "b90864b4-19a4-49c5-a02c-74ad57e2e5f5",
        "status": {
            "errorCode": 0,
            "failureReason": "Other.",
            "additionalDetails": None,
        },
        "deviceDetail": {
            "deviceId": "",
            "displayName": "",
            "operatingSystem": "Linux",
            "browser": "Chrome 103.0.0",
            "isCompliant": False,
            "isManaged": False,
            "trustType": "",
        },
        "location": {
            "city": "Paris",
            "state": "Paris",
            "countryOrRegion": "FR",
            "geoCoordinates": {
                "altitude": None,
                "latitude": 48.86023,
                "longitude": 2.34107,
            },
        },
        "appliedConditionalAccessPolicies": [],
        "authenticationContextClassReferences": [],
        "authenticationProcessingDetails": [
            {"key": "Login Hint Present", "value": "True"},
            {"key": "Root Key Type", "value": "Unknown"},
        ],
        "networkLocationDetails": [],
        "authenticationDetails": [
            {
                "authenticationStepDateTime": "2022-07-04T15:44:18Z",
                "authenticationMethod": "Previously satisfied",
                "authenticationMethodDetail": None,
                "succeeded": True,
                "authenticationStepResultDetail": "First factor requirement satisfied by claim in the token",
                "authenticationStepRequirement": "",
            }
        ],
        "authenticationRequirementPolicies": [],
        "sessionLifetimePolicies": [],
        "privateLinkDetails": {
            "policyId": "",
            "policyName": "",
            "resourceId": "",
            "policyTenantId": "",
        },
    },
]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "user_identifier, expected_filter",
    [
        (
            "00000000-0000-4000-8000-000000000001",
            "userId eq '00000000-0000-4000-8000-000000000001' "
            "or userPrincipalName eq '00000000-0000-4000-8000-000000000001'",
        ),
        (
            "test@example.com",
            "userId eq 'test@example.com' or userPrincipalName eq 'test@example.com'",
        ),
        (
            "o'connor@example.com",
            "userId eq 'o''connor@example.com' or userPrincipalName eq 'o''connor@example.com'",
        ),
    ],
)
async def test_get_signins(user_identifier, expected_filter):
    action = configured_action(GetSignInsAction)

    expected = {"value": SIGN_INS}
    value_expected = {"signIns": SIGN_INS}
    response = requests.Response()
    response._content = json.dumps(expected).encode("utf-8")
    response.status_code = 200

    async_mock = AsyncMock(return_value=response)
    with patch.object(
        GetSignInsAction,
        "query_get_user_signin",
        side_effect=async_mock,
    ):
        results = await action.run({"id": user_identifier})

        assert results == value_expected
        async_mock.assert_awaited_once()
        request_configuration = async_mock.await_args.args[0]
        assert request_configuration.query_parameters.filter == expected_filter


@pytest.mark.asyncio
async def test_query_get_user_signin_lists_the_sign_ins():
    action = configured_action(GetSignInsAction)
    client = graph_client_mock(action)
    client.audit_logs.sign_ins.get = AsyncMock(return_value="response")

    assert await action.query_get_user_signin("configuration") == "response"
    client.audit_logs.sign_ins.get.assert_awaited_once_with(request_configuration="configuration")


def test_signins_results_model_documents_the_graph_sign_in_fields():
    from microsoft_entra_id_modules.azure_ad.actions.action_get_signins import GetSignInsResults, SignIn

    assert len(SignIn.model_fields) == 59
    assert GetSignInsResults.model_json_schema()["properties"]["signIns"]["items"] == {"$ref": "#/$defs/SignIn"}
