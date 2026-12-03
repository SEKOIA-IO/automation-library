from pydantic import BaseModel, Field


class OpenCTIModuleConfiguration(BaseModel):
    base_url: str = Field(..., description="HTTPS base URL of the OpenCTI platform, without /graphql")
    api_token: str = Field(..., description="API token of the OpenCTI user", json_schema_extra={"secret": True})
    verify_certificate: bool = Field(True, description="Verify the TLS certificate of the platform")
    ca_certificate: str | None = Field(
        None,
        description="PEM CA certificate for platforms behind an internal PKI",
        json_schema_extra={"secret": True},
    )
