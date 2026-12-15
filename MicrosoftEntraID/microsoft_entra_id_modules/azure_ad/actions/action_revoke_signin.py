from kiota_abstractions.base_request_configuration import RequestConfiguration
from kiota_abstractions.default_query_parameters import QueryParameters
from kiota_abstractions.native_response_handler import NativeResponseHandler
from kiota_http.middleware.options import ResponseHandlerOption

from microsoft_entra_id_modules.azure_ad.actions.action_base import (
    MicrosoftGraphAction,
    SingleUserArguments,
)


class RevokeSignInsSessionsAction(MicrosoftGraphAction):
    name = "Revoke SignIns Sessions"
    description = "Invalidates all the refresh tokens issued to applications for a user. Requires the User.ReadWrite.All or Directory.ReadWrite.All permissions."  # noqa: E501

    async def query_revoke_signin(self, sign_in_param, req_conf):
        return await self.client.users.by_user_id(sign_in_param).revoke_sign_in_sessions.post(
            request_configuration=req_conf
        )

    async def run(self, arguments: SingleUserArguments):
        request_configuration: RequestConfiguration[QueryParameters] = RequestConfiguration(
            options=[ResponseHandlerOption(NativeResponseHandler())],
        )
        sign_in_param = arguments.id or arguments.userPrincipalName

        response = await self.query_revoke_signin(sign_in_param, request_configuration)

        response.raise_for_status()
