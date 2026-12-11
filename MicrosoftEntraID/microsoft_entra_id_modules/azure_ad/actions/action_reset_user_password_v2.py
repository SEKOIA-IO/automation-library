from functools import cached_property

from kiota_abstractions.base_request_configuration import RequestConfiguration
from msgraph import GraphServiceClient
from msgraph.generated.models.password_profile import PasswordProfile
from msgraph.generated.models.user import User

from microsoft_entra_id_modules.azure_ad.actions.action_base import (
    MicrosoftGraphAction,
    RequiredTwoUserArgumentsV2,
)
from microsoft_entra_id_modules.azure_ad.utils import generate_password
from microsoft_entra_id_modules.graph_client import create_graph_client


class ResetUserPasswordActionV2(MicrosoftGraphAction):
    name = "Reset User Password Through Patching Password Profile"
    description = (
        "Resets a user's password by patching passwordProfile. "
        "Requires User-PasswordProfile.ReadWrite.All (Application), admin consent "
        "and appropriate Entra role assignment."
    )

    @cached_property
    def client(self) -> GraphServiceClient:
        """
        Recommended is ClientSecretCredential. Switch here to it instead of UsernamePasswordCredential
        But the same permissions ReadWrite are still required
        More info here: https://learn.microsoft.com/en-us/graph/api/user-update?view=graph-rest-1.0&tabs=http
        """
        _, client = create_graph_client(
            tenant_id=self.module.configuration.tenant_id,
            client_id=self.module.configuration.client_id,
            client_secret=self.module.configuration.client_secret,
        )

        return client

    async def query_reset_user_password(
        self,
        user_id_or_upn: str,
        new_password: str,
        force_change_password_next_sign_in: bool,
        force_change_password_next_sign_in_with_mfa: bool | None = None,
    ):
        # https://learn.microsoft.com/en-us/graph/api/resources/passwordprofile?view=graph-rest-1.0
        # Looks like `force_change_password_next_sign_in_with_mfa`
        # works only if `force_change_password_next_sign_in` is true
        password_profile = PasswordProfile(
            password=new_password,
            force_change_password_next_sign_in=force_change_password_next_sign_in,
            force_change_password_next_sign_in_with_mfa=force_change_password_next_sign_in_with_mfa,
        )

        body = User(password_profile=password_profile)

        # Graph API can return the updated resource with `Prefer` header
        # Otherwise PATCH will return 204 No Content. For now it is ok but check later
        #
        # request_config: RequestConfiguration[QueryParameters] = RequestConfiguration(
        #     options=[ResponseHandlerOption(NativeResponseHandler())],
        # )
        # request_config.headers.add("Prefer", "return=representation")

        # Without NativeResponseHandler it will raise APIError in case of error
        # No need to reraise again with raise_for_status
        await self.client.users.by_user_id(user_id_or_upn).patch(
            body=body,
            request_configuration=RequestConfiguration(),
        )

    async def run(self, arguments: RequiredTwoUserArgumentsV2) -> dict[str, str]:
        new_password = (arguments.userNewPassword or "").strip()
        if not new_password:
            new_password = generate_password()

        user_id_or_upn = (arguments.id or arguments.userPrincipalName or "").strip()
        if not user_id_or_upn:
            raise ValueError("User id or principal name is required for this operation.")

        await self.query_reset_user_password(
            user_id_or_upn=user_id_or_upn,
            new_password=new_password,
            force_change_password_next_sign_in=arguments.forceChangePasswordNextSignIn,
            force_change_password_next_sign_in_with_mfa=arguments.forceChangePasswordNextSignInWithMfa,
        )

        return {
            "newPassword": new_password,
        }
