from pydantic import BaseModel, Field
from sekoia_automation.module import Module


class StormshieldSNSConfiguration(BaseModel):
    url: str = Field(..., description="Base URL of the Stormshield SNS API")
    api_token: str = Field(..., description="API token used to authenticate", json_schema_extra={"secret": True})


class StormshieldSNSModule(Module):
    configuration: StormshieldSNSConfiguration
