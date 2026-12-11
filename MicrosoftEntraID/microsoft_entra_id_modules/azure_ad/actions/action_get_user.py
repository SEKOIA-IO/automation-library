from kiota_abstractions.base_request_configuration import RequestConfiguration
from kiota_abstractions.native_response_handler import NativeResponseHandler
from kiota_http.middleware.options import ResponseHandlerOption
from msgraph.generated.users.item.user_item_request_builder import UserItemRequestBuilder
from pydantic.v1 import BaseModel

from microsoft_entra_id_modules.azure_ad.actions.action_base import (
    MicrosoftGraphAction,
    RequiredSingleUserArguments,
)


class GetUserResults(BaseModel):
    id: str | None
    accountEnabled: bool
    assignedLicenses: list | None
    city: str | None
    companyName: str | None
    country: str | None
    createdDateTime: str | None
    creationType: str | None
    deletedDateTime: str | None
    department: str | None
    displayName: str | None
    identities: list | None
    jobTitle: str | None
    lastPasswordChangeDateTime: str | None
    mail: str | None
    mobilePhone: str | None
    userPrincipalName: str | None


class GetUserAction(MicrosoftGraphAction):
    name = "Get User"
    description = "Get information about an Azure Active Directory user. Requires the User.Read.All app permission."
    # results_model doesn't support async model
    # results_model = GetUserResults

    async def query_get_user(self, user_param, req_conf):
        return await self.client.users.by_user_id(user_param).get(request_configuration=req_conf)

    async def run(self, arguments: RequiredSingleUserArguments):
        query_params = UserItemRequestBuilder.UserItemRequestBuilderGetQueryParameters(
            # select requires a list of strings, so we need to convert the keys of the schema to a list
            select=list(GetUserResults.schema()["properties"].keys()),
        )
        request_configuration = RequestConfiguration(
            options=[ResponseHandlerOption(NativeResponseHandler())], query_parameters=query_params
        )
        user_param = arguments.id or arguments.userPrincipalName

        response = await self.query_get_user(user_param, request_configuration)

        response.raise_for_status()

        return response.json()
