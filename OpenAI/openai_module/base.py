from pydantic import BaseModel, Field
from sekoia_automation.module import Module


class OpenAIConfiguration(BaseModel):
    api_key: str = Field(
        description="API Key to use to connect to OpenAI API endpoints", json_schema_extra={"secret": True}
    )


class OpenAIModule(Module):
    configuration: OpenAIConfiguration
