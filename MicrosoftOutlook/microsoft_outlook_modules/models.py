from typing import Annotated

from pydantic import BaseModel, Field, SecretStr, StringConstraints

GraphIdentifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class MicrosoftOutlookModuleConfiguration(BaseModel):
    """Represent configuration values required to authenticate to Microsoft Graph."""

    tenant_id: str = Field(..., description="ID of the Azure AD tenant")
    client_id: str = Field(
        ...,
        description="Client ID. An application needs to be created in the Azure Portal and assigned relevant "
        "permissions. Its Client ID should then be used in this configuration.",
    )
    client_secret: SecretStr = Field(
        description="Client Secret associated with the registered application. Admin Consent has to be granted to the "
        "application for it to work.",
    )
