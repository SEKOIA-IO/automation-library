from pydantic import BaseModel, Field


class NewRelicModuleConfiguration(BaseModel):
    base_url: str = Field(..., description="Base URL")
    api_key: str = Field(..., description="API key", json_schema_extra={"secret": True})
