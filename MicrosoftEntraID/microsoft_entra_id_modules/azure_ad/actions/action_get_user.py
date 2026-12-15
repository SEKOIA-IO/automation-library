from kiota_abstractions.base_request_configuration import RequestConfiguration
from kiota_abstractions.native_response_handler import NativeResponseHandler
from kiota_http.middleware.options import ResponseHandlerOption
from msgraph.generated.users.item.user_item_request_builder import UserItemRequestBuilder
from pydantic import BaseModel

from microsoft_entra_id_modules.azure_ad.actions.action_base import (
    MicrosoftGraphAction,
    RequiredSingleUserArguments,
)


class GetUserResults(BaseModel):
    id: str | None = None
    accountEnabled: bool
    assignedLicenses: list | None = None
    city: str | None = None
    companyName: str | None = None
    country: str | None = None
    createdDateTime: str | None = None
    creationType: str | None = None
    deletedDateTime: str | None = None
    department: str | None = None
    displayName: str | None = None
    identities: list | None = None
    jobTitle: str | None = None
    lastPasswordChangeDateTime: str | None = None
    mail: str | None = None
    mobilePhone: str | None = None
    userPrincipalName: str | None = None


class GetUserAction(MicrosoftGraphAction):
    name = "Get User"
    description = "Get information about an Azure Active Directory user. Requires the User.Read.All app permission."
    # results_model doesn't support async model
    # results_model = GetUserResults

    async def query_get_user(self, user_param, req_conf):
        return await self.client.users.by_user_id(user_param).get(request_configuration=req_conf)

    async def run(self, arguments: RequiredSingleUserArguments):
        query_params = UserItemRequestBuilder.UserItemRequestBuilderGetQueryParameters(
            # select requires a list of strings: the field names of the results model
            select=list(GetUserResults.model_fields),
        )
        request_configuration = RequestConfiguration(
            options=[ResponseHandlerOption(NativeResponseHandler())], query_parameters=query_params
        )
        user_param = arguments.id or arguments.userPrincipalName

        response = await self.query_get_user(user_param, request_configuration)

        response.raise_for_status()

        return response.json()
