from datetime import UTC, datetime, timedelta
from typing import Any

import requests
from requests.auth import HTTPBasicAuth
from sekoia_automation.account_validator import AccountValidator

from withsecure import WithSecureModule
from withsecure.client.auth import API_AUTHENTICATION_URL
from withsecure.constants import API_LIST_DEVICES_URL, API_SECURITY_EVENTS_URL


class WithSecureAccountValidator(AccountValidator):
    """
    Validate the API client against the endpoints read by the connectors: one call each, without the retries
    of the module client, so the account form gets a quick answer.
    The write scope of the response actions is not required: a read-only API client is valid for the connectors.
    """

    module: WithSecureModule

    SCOPE = "connect.api.read"
    TIMEOUT = (5, 30)
    MAX_BODY = 300

    def _fail(self, message: str) -> bool:
        self.log(message=message, level="error")
        self.error(message)
        return False

    def _detail(self, response: requests.Response) -> str:
        try:
            payload = response.json()
        except ValueError:
            return response.text[: self.MAX_BODY]
        if isinstance(payload, dict):
            detail = payload.get("error_description") or payload.get("message")
            if detail:
                return str(detail)[: self.MAX_BODY]
        return response.text[: self.MAX_BODY]

    def _call(self, description: str, method: str, url: str, **kwargs: Any) -> requests.Response | None:
        try:
            return requests.request(method, url, timeout=self.TIMEOUT, **kwargs)
        except requests.exceptions.SSLError as error:
            self._fail(f"TLS error while trying to {description}: {error}")
        except requests.exceptions.Timeout:
            self._fail(f"Timeout while trying to {description}")
        except requests.exceptions.ConnectionError as error:
            self._fail(f"Unable to reach the WithSecure API to {description}: {error}")
        except Exception as error:
            self._fail(f"Unexpected error while trying to {description}: {str(error) or repr(error)}")
        return None

    def _get_token(self) -> str | None:
        configuration = self.module.configuration
        response = self._call(
            "authenticate",
            "POST",
            API_AUTHENTICATION_URL,
            auth=HTTPBasicAuth(configuration.client_id.strip(), configuration.secret),
            data={"grant_type": "client_credentials", "scope": self.SCOPE},
        )
        if response is None:
            return None
        if response.status_code in (400, 401):
            self._fail(
                f"Authentication on the WithSecure API failed ({response.status_code}: {self._detail(response)}): "
                f"check the client ID and the secret, and that the API client is allowed the {self.SCOPE} scope"
            )
            return None
        if not response.ok:
            self._fail(
                f"Authentication on the WithSecure API failed ({response.status_code}): {self._detail(response)}"
            )
            return None

        try:
            return str(response.json()["access_token"])
        except ValueError, KeyError, TypeError:
            self._fail("Authentication on the WithSecure API returned no access token")
            return None

    def _probes(self) -> list[tuple[str, str, str, dict[str, Any]]]:
        """(description, method, url, request arguments) of each endpoint the connectors read."""
        return [
            ("list the devices", "GET", API_LIST_DEVICES_URL, {"params": {"limit": 1}}),
            (
                "read the security events",
                "POST",
                API_SECURITY_EVENTS_URL,
                {
                    "data": {
                        "persistenceTimestampStart": (datetime.now(UTC) - timedelta(minutes=5)).isoformat(),
                        "limit": 1,
                    }
                },
            ),
        ]

    def validate(self) -> bool:
        token = self._get_token()
        if token is None:
            return False

        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        for description, method, url, kwargs in self._probes():
            response = self._call(description, method, url, headers=headers, **kwargs)
            if response is None:
                return False
            if response.status_code in (401, 403):
                return self._fail(
                    f"The WithSecure API client is not allowed to {description} "
                    f"({response.status_code}: {self._detail(response)})"
                )
            if not response.ok:
                return self._fail(
                    f"The WithSecure API failed to {description} ({response.status_code}: {self._detail(response)})"
                )

        self.log(message="WithSecure credentials validated", level="info")
        return True
