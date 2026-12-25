from pydantic import BaseModel, Field
from sekoia_automation.module import Module


class NozomiConfiguration(BaseModel):
    key_name: str = Field(..., description="Nozomi Networks API key name")
    key_token: str = Field(..., description="Nozomi Networks API key token", json_schema_extra={"secret": True})
    base_url: str = Field(..., description="Base URL of the Nozomi Networks instance (Vantage, Guardian or CMC)")
    verify_certificate: bool = Field(
        True, description="Verify the TLS certificate of the Guardian or CMC (disable for a self-signed certificate)"
    )


class NozomiModule(Module):
    configuration: NozomiConfiguration
