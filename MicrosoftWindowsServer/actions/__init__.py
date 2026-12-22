"""MicrosoftModule."""

from pydantic import BaseModel, Field
from sekoia_automation.module import Module


class MicrosoftModuleConfiguration(BaseModel):
    """Configuration for MicrosoftModule."""

    username: str = Field(description="Microsoft Remote Server username")
    password: str = Field(description="Microsoft Remote Server password", json_schema_extra={"secret": True})


class MicrosoftModule(Module):
    """MicrosoftModule."""

    configuration: MicrosoftModuleConfiguration
