from functools import cached_property

from azure.core.exceptions import ClientAuthenticationError
from azure.identity import UsernamePasswordCredential
from kiota_abstractions.base_request_configuration import RequestConfiguration
from kiota_abstractions.default_query_parameters import QueryParameters
from kiota_abstractions.native_response_handler import NativeResponseHandler
from kiota_http.middleware.options import ResponseHandlerOption
from msgraph import GraphServiceClient
from msgraph.generated.users.item.authentication.methods.item.reset_password.reset_password_post_request_body import (
    ResetPasswordPostRequestBody,
)

from microsoft_entra_id_modules.azure_ad.actions.action_base import (
    MicrosoftGraphAction,
    RequiredTwoUserArguments,
)
from microsoft_entra_id_modules.azure_ad.delegated_credential import ConfidentialUsernamePasswordCredential


class ResetUserPasswordAction(MicrosoftGraphAction):
    name = "Reset User Password [DEPRECATED]"
    description = (
        "Reset a user's password. You will need UserAuthenticationMethod.ReadWrite. All delegated permission."
    )

    async def query_list_user_methods(self, user_param, req_conf):
        return await self.client.users.by_user_id(user_param).authentication.password_methods.get(
            request_configuration=req_conf
        )

    @cached_property
    def client(self):
        """
        Used client with preconfigured scopes for password reset action
        It's not a good practice to use. But the app permission is not supported for this action.
        More information about it here:
        https://learn.microsoft.com/en-us/python/api/azure-identity/azure.identity.usernamepasswordcredential?view=azure-python

        If a client secret is configured, the application authenticates as a confidential client:
        "Allow public client flows" is then not required on the app registration.
        The token remains a delegated token of the delegated account in both cases.
        """
        configuration = self.module.configuration
        if configuration.client_secret:
            credentials = ConfidentialUsernamePasswordCredential(
                tenant_id=configuration.tenant_id,
                client_id=configuration.client_id,
                client_secret=configuration.client_secret,
                username=configuration.username,
                password=configuration.password,
            )
        else:
            credentials = UsernamePasswordCredential(
                client_id=configuration.client_id,
                username=configuration.username,
                password=configuration.password,
                tenant_id=configuration.tenant_id,
            )

        # https://learn.microsoft.com/en-us/graph/authenticationmethods-get-started
        # Put scopes explicitly in order to follow documentation and avoid issues
        scopes = ["UserAuthenticationMethod.ReadWrite.All"]

        return GraphServiceClient(credentials=credentials, scopes=scopes)

    async def query_reset_user_password(self, user_param, id_methods, req_body, req_conf):
        return (
            await self.client.users.by_user_id(user_param)
            .authentication.methods.by_authentication_method_id(id_methods)
            .reset_password.post(body=req_body, request_configuration=req_conf)
        )

    async def run(self, arguments: RequiredTwoUserArguments):
        request_configuration: RequestConfiguration[QueryParameters] = RequestConfiguration(
            options=[ResponseHandlerOption(NativeResponseHandler())],
        )
        user_param = arguments.id or arguments.userPrincipalName

        try:
            response_list_methods = await self.query_list_user_methods(user_param, request_configuration)
        except ClientAuthenticationError as error:
            self.error(f"Authentication of the delegated account failed: {error.message}")
            return None

        response_list_methods.raise_for_status()

        id_methods = response_list_methods.json().get("value")[0].get("id")
        request_body = ResetPasswordPostRequestBody(new_password=arguments.userNewPassword)

        response = await self.query_reset_user_password(user_param, id_methods, request_body, request_configuration)

        response.raise_for_status()
