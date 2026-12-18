from pydantic import BaseModel, Field
from sekoia_automation.module import Module


class WatchGuardConfiguration(BaseModel):
    username: str = Field(..., description="WatchGuard username")
    password: str = Field(..., description="WatchGuard password", json_schema_extra={"secret": True})
    account_id: str = Field(..., description="WatchGuard account ID")
    application_key: str = Field(..., description="WatchGuard application key", json_schema_extra={"secret": True})
    base_url: str = Field(
        "https://api.deu.cloud.watchguard.com",
        description="Base URL for WatchGuard API",
    )


class WatchGuardModule(Module):
    configuration: WatchGuardConfiguration
