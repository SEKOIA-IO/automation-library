from typing import Any

from sekoia_automation.account_validator import AccountValidator

from opencti_modules import OpenCTIModule
from opencti_modules.base import describe_error, make_client


class OpenCTIAccountValidator(AccountValidator):
    """Check that the URL, the TLS settings and the API token work. No server version check."""

    module: OpenCTIModule

    def validate(self) -> bool:
        try:
            client = make_client(self.module, lambda message, level: self.log(message, level=level))  # type: ignore[arg-type]
            # Cheapest authenticated call, and it raises with the real reason (unlike client.health_check(), which logs
            # and returns False). It needs Access knowledge (or the marking / access settings capabilities): a user
            # without it is rejected here, as it would be by every action
            client.marking_definition.list(first=1, customAttributes="id")
            return True
        except Exception as exc:
            message = describe_error(exc, self._url) or f"Unexpected error: {exc!r}"

        error_message = f"Error while validating the OpenCTI account: {message}"
        self.log(error_message, level="error")
        # Without self.error() the platform has no message to display and shows "Unknown error"
        self.error(error_message)
        return False

    @property
    def _url(self) -> str:
        configuration: Any = self.module.configuration
        return str(getattr(configuration, "base_url", "<unknown url>"))
