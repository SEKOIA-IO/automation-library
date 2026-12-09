from posixpath import join as urljoin
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, ValidationInfo, field_validator
from requests import Response, Session

from sekoiaio.operation_center.base_sol import BaseSolAction
from sekoiaio.operation_center.constants import base_url

DEFAULT_LIMIT = 100
MAX_LIMIT = 1000


class GetSOLResultsArguments(BaseModel):
    """Input arguments for the GetSOLResults action."""

    uuid: str = Field(..., description="The identifier (UUID or short id) of the alert")
    limit: int = Field(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)
    offset: int = Field(0, ge=0)

    @field_validator("uuid")
    @classmethod
    def validate_uuid(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("The alert identifier must not be empty")

        if not value.startswith("AL"):
            try:
                UUID(value)
            except ValueError:
                raise ValueError(f"Invalid alert identifier: {value}")

        return value

    @field_validator("limit", "offset", mode="before")
    @classmethod
    def default_when_unset(cls, value: Any, info: ValidationInfo) -> Any:
        # The playbook node sends every declared argument, unset ones included.
        if value is None or value == "":
            return DEFAULT_LIMIT if info.field_name == "limit" else 0
        return value


class GetSOLResultsResults(BaseModel):
    """Output returned by the GetSOLResults action."""

    total: int
    fields: list[dict[str, str]]
    items: list[dict[str, Any]]
    all_results_deleted: bool = False
    has_more: bool


class GetSOLResults(BaseSolAction):
    """Return the rows of a SOL or Event Drop alert, as shown in the alert's Results tab."""

    http_session: Session

    results_model = GetSOLResultsResults

    def _url(self, path: str) -> str:
        return urljoin(self.module.configuration["base_url"], path)

    def _fail(self, message: str, response: Response) -> None:
        self.log(
            f"{message}: HTTP {response.status_code}",
            level="error",
            status_code=response.status_code,
            response=response.text,
        )
        self.error(f"{message}: HTTP {response.status_code}")

    def get_short_id(self, alert_uuid: str) -> str | None:
        """Return the short id of the alert with this UUID, or None when it cannot be read."""
        response = self.http_session.get(self._url(f"{base_url}alerts/{alert_uuid}"), timeout=60)
        if not response.ok:
            self._fail(f"Unable to retrieve the alert {alert_uuid}", response)
            return None

        return response.json()["short_id"]

    def run(self, arguments: GetSOLResultsArguments) -> dict | None:
        # Once retries are exhausted, keep the last response to report its status rather than raise RetryError.
        self.configure_http_session(raise_on_status=False)

        short_id: str | None = arguments.uuid
        if not arguments.uuid.startswith("AL"):
            short_id = self.get_short_id(arguments.uuid)
            if short_id is None:
                return None

        response = self.http_session.get(
            self._url(f"api/v1/notebooks/sol_detection/{short_id}/results"),
            params={"limit": arguments.limit, "offset": arguments.offset},
            timeout=60,
        )
        if not response.ok:
            self._fail(f"Unable to retrieve the results of the alert {short_id}", response)
            return None

        content = response.json()
        return {
            "total": content["total"],
            "fields": content["fields"],
            "items": content["items"],
            "all_results_deleted": content.get("all_results_deleted", False),
            "has_more": arguments.offset + len(content["items"]) < content["total"],
        }
