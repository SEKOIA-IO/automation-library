"""Package for the Vectra module and connectors."""

from pydantic import BaseModel, Field
from sekoia_automation.module import Module


class VectraModuleConfiguration(BaseModel):
    base_url: str = Field(
        description="Base url to interact with Vectra API",
    )
    client_id: str = Field(..., description="Client Id to interact with Vectra API")
    client_secret: str = Field(description="Secret key to work with Vectra API", json_schema_extra={"secret": True})


class VectraModule(Module):
    configuration: VectraModuleConfiguration
