from typing import Literal

from pydantic import BaseModel, Field


class SMTPModuleConfiguration(BaseModel):
    host: str
    port: int = 587
    security: Literal["starttls", "ssl", "none"] = "starttls"
    username: str | None = None
    password: str | None = Field(
        None, description="Password used to authenticate on the SMTP server", json_schema_extra={"secret": True}
    )
    sender: str
