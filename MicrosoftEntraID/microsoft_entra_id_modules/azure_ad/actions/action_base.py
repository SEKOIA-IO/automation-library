import asyncio
from functools import cached_property
from traceback import format_exc

import sentry_sdk
from msgraph import GraphServiceClient
from pydantic import BaseModel, Field, model_validator
from sekoia_automation.action import Action

from microsoft_entra_id_modules.azure_ad.module import AzureADModule
from microsoft_entra_id_modules.graph_client import create_graph_client


class AsyncAction(Action):
    def execute(self) -> None:
        try:
            self._ensure_data_path_set()
            self.set_task_as_running()
            self._results = asyncio.run(self.run(self.arguments))
        except Exception:
            self.error(f"An unexpected error occured: {format_exc()}")
            sentry_sdk.capture_exception()

        self.send_results()


class MicrosoftGraphAction(AsyncAction):
    module: AzureADModule

    _client: GraphServiceClient | None = None

    @cached_property
    def client(self) -> GraphServiceClient:
        if self._client is None:
            _, self._client = create_graph_client(
                tenant_id=self.module.configuration.tenant_id,
                client_id=self.module.configuration.client_id,
                client_secret=self.module.configuration.client_secret,
            )

        return self._client


class ApplicationArguments(BaseModel):
    objectId: str | None = Field(
        default=None, description="ID object of the app. you can find it in the app overview."
    )


class IdArguments(BaseModel):
    id: str | None = Field(default=None, description="ID or userPrincipalName (UPN) of the user.")


class SingleUserArguments(BaseModel):
    id: str | None = Field(default=None, description="ID of the user. id or userPrincipalName should be specified.")
    userPrincipalName: str | None = Field(
        default=None,
        description="Principal Name of the user. id or userPrincipalName should be specified.",
    )


class RequiredSingleUserArguments(SingleUserArguments):
    @model_validator(mode="before")
    @classmethod
    def validate_id_or_user_principal_name(cls, values):
        if not (values.get("id") or values.get("userPrincipalName")):
            raise ValueError("'id' or 'userPrincipalName' should be specified")
        return values


class RequiredTwoUserArguments(SingleUserArguments):
    userNewPassword: str | None = Field(
        default=None,
        description="New password required to reset the old one of course.",
    )

    @model_validator(mode="before")
    @classmethod
    def validate_two_arguments(cls, values):
        if not ((values.get("id") or values.get("userPrincipalName")) and values.get("userNewPassword")):
            raise ValueError("'userNewPassword' and either 'id' or 'userPrincipalName' must be specified")

        return values


class RequiredTwoUserArgumentsV2(SingleUserArguments):
    userNewPassword: str | None = Field(
        default=None,
        description="New password. If not specified, it will be auto generated.",
    )

    forceChangePasswordNextSignIn: bool = Field(
        default=True,
        description="Force change password next sign in",
    )

    forceChangePasswordNextSignInWithMfa: bool | None = Field(
        default=None,
        description="Force change password next sign in with Mfa",
    )

    @model_validator(mode="before")
    @classmethod
    def validate_values(cls, values):
        user_principal_name = values.get("id") or values.get("userPrincipalName")
        if not user_principal_name:
            raise ValueError("'id' or 'userPrincipalName' should be specified")
        return values
