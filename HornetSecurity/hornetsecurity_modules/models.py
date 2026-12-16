from pydantic import BaseModel, Field


class HornetsecurityModuleConfiguration(BaseModel):
    api_token: str = Field(description="API token for the Hornetsecurity platform", json_schema_extra={"secret": True})
    hostname: str = Field(
        "https://cp.hornetsecurity.com/api/v0",
        description="API url of the Hornetsecurity platform",
    )
