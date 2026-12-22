from pydantic import BaseModel, Field


class ThinkstCanaryModuleConfiguration(BaseModel):
    base_url: str = Field(..., description="Base URL")
    auth_token: str = Field(description="Auth token", json_schema_extra={"secret": True})
