from kiota_abstractions.base_request_configuration import RequestConfiguration
from kiota_abstractions.native_response_handler import NativeResponseHandler
from kiota_http.middleware.options import ResponseHandlerOption
from msgraph.generated.audit_logs.sign_ins.sign_ins_request_builder import SignInsRequestBuilder
from pydantic import BaseModel

from microsoft_entra_id_modules.azure_ad.actions.action_base import (
    IdArguments,
    MicrosoftGraphAction,
)


class DeviceDetail(BaseModel):
    browser: str | None = None
    deviceId: str | None = None
    displayName: str | None = None
    isCompliant: bool
    isManaged: bool
    operatingSystem: str | None = None
    trustType: str | None = None


class GeoCoordinates(BaseModel):
    altitude: float | None = None
    latitude: float
    longitude: float


class SignInLocation(BaseModel):
    city: str | None = None
    countryOrRegion: str | None = None
    geoCoordinates: GeoCoordinates | None = None
    state: str | None = None


class SignInStatus(BaseModel):
    additionalDetails: str | None = None
    errorCode: int
    failureReason: str | None = None


class SignIn(BaseModel):
    appDisplayName: str | None = None
    appId: str | None = None
    appliedConditionalAccessPolicies: list
    authenticationContextClassReferences: list
    authenticationDetails: list
    authenticationMethodsUsed: list[str]
    authenticationProcessingDetails: list
    authenticationProtocol: str | None = None
    authenticationRequirement: str | None = None
    authenticationRequirementPolicies: list
    autonomousSystemNumber: int
    clientAppUsed: str | None = None
    clientCredentialType: str | None = None
    conditionalAccessStatus: str | None = None
    correlationId: str | None = None
    createdDateTime: str | None = None
    crossTenantAccessType: str | None = None
    deviceDetail: DeviceDetail
    federatedCredentialId: str | None = None
    flaggedForReview: bool
    homeTenantId: str | None = None
    homeTenantName: str | None = None
    id: str | None = None
    incomingTokenType: str | None = None
    ipAddress: str | None = None
    ipAddressFromResourceProvider: str | None = None
    isInteractive: bool
    isTenantRestricted: bool
    location: SignInLocation
    networkLocationDetails: list
    originalRequestId: str | None = None
    privateLinkDetails: dict
    processingTimeInMilliseconds: int
    resourceDisplayName: str | None = None
    resourceId: str | None = None
    resourceServicePrincipalId: str | None = None
    resourceTenantId: str | None = None
    riskDetail: str | None = None
    riskEventTypes_v2: list
    riskLevelAggregated: str | None = None
    riskLevelDuringSignIn: str | None = None
    riskState: str | None = None
    servicePrincipalCredentialKeyId: str | None = None
    servicePrincipalCredentialThumbprint: str | None = None
    servicePrincipalId: str | None = None
    servicePrincipalName: str | None = None
    sessionLifetimePolicies: list
    signInEventTypes: list[str]
    signInIdentifier: str | None = None
    signInIdentifierType: str | None = None
    status: SignInStatus
    tokenIssuerName: str | None = None
    tokenIssuerType: str | None = None
    uniqueTokenIdentifier: str | None = None
    userAgent: str | None = None
    userDisplayName: str | None = None
    userId: str | None = None
    userPrincipalName: str | None = None
    userType: str | None = None


class GetSignInsResults(BaseModel):
    signIns: list[SignIn]


class GetSignInsAction(MicrosoftGraphAction):
    name = "Get SignIns"
    description = "Get the last sign ins of an Azure AD user. Requires the AuditLog.Read.All and Directory.Read.All app permissions."  # noqa: E501
    # results_model doesn't support async model
    # results_model = GetSignInsResults

    async def query_get_user_signin(self, req_conf):
        return await self.client.audit_logs.sign_ins.get(request_configuration=req_conf)

    async def run(self, arguments: IdArguments):
        user_identifier = (arguments.id or "").replace("'", "''")
        query_params = SignInsRequestBuilder.SignInsRequestBuilderGetQueryParameters(
            filter=f"userId eq '{user_identifier}' or userPrincipalName eq '{user_identifier}'"
        )
        request_configuration = RequestConfiguration(
            options=[ResponseHandlerOption(NativeResponseHandler())], query_parameters=query_params
        )

        response = await self.query_get_user_signin(request_configuration)

        response.raise_for_status()

        return {"signIns": response.json()["value"]}
