from pydantic import BaseModel, Field
from sekoia_automation.module import Module


class AzureADConfiguration(BaseModel):
    tenant_id: str = Field(..., description="ID of the Azure AD tenant")
    username: str | None = Field(default=None, description="")
    password: str | None = Field(default=None, description="", json_schema_extra={"secret": True})
    client_id: str = Field(
        ...,
        description="Client ID. An application needs to be created in the Azure Portal and assigned relevent permissions. Its Client ID should then be used in this configuration.",  # noqa: E501
    )
    client_secret: str = Field(
        description="Client Secret associated with the registered application. Admin Consent has to be granted to the application for it to work.",  # noqa: E501
        json_schema_extra={"secret": True},
    )


class AzureADModule(Module):
    configuration: AzureADConfiguration
