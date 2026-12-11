from kiota_abstractions.base_request_configuration import RequestConfiguration
from kiota_abstractions.default_query_parameters import QueryParameters
from kiota_abstractions.native_response_handler import NativeResponseHandler
from kiota_http.middleware.options import ResponseHandlerOption
from msgraph.generated.models.user import User

from microsoft_entra_id_modules.azure_ad.actions.action_base import (
    MicrosoftGraphAction,
    RequiredSingleUserArguments,
)


class DisableUserAction(MicrosoftGraphAction):
    name = "Disable User"
    description = "Disable an Azure Active Directory user. Requires the User.ReadWrite.All app permission."

    async def query_disable_user(self, user_param, req_body, req_conf):
        return await self.client.users.by_user_id(user_param).patch(body=req_body, request_configuration=req_conf)

    async def run(self, arguments: RequiredSingleUserArguments):
        request_body = User(account_enabled=False)
        request_configuration: RequestConfiguration[QueryParameters] = RequestConfiguration(
            options=[ResponseHandlerOption(NativeResponseHandler())],
        )
        user_param = arguments.id or arguments.userPrincipalName

        response = await self.query_disable_user(user_param, request_body, request_configuration)

        response.raise_for_status()
