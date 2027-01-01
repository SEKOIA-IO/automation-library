from pydantic import BaseModel, Field


class SecuserveModuleConfiguration(BaseModel):
    api_host: str = Field(
        "https://www.security-mail.net",
        description="URL of the e-securemail administration console",
        pattern=r"^https://",
    )
    api_key: str = Field(
        description="SIEM API key of the domain, found in the e-securemail console",
        json_schema_extra={"secret": True},
    )
