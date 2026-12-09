from datetime import UTC, datetime, timedelta

import requests
from sekoia_automation.account_validator import AccountValidator

from secuserve_modules import SecuserveModule

TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


class SecuserveAccountValidator(AccountValidator):
    module: SecuserveModule

    def fail(self, message: str) -> bool:
        self.log(message, level="error")
        self.error(message)
        return False

    def validate(self) -> bool:
        # a one-second period, one hour ago: the credentials are checked without
        # downloading more than a handful of events
        moment = (datetime.now(UTC) - timedelta(hours=1)).strftime(TIME_FORMAT)

        try:
            response = requests.get(
                f"{self.module.configuration.api_host.rstrip('/')}/siem/suivi",
                params={"format": "flat", "interval": f"{moment}/{moment}"},
                headers={"Authorization": f"Bearer {self.module.configuration.api_key}"},
                timeout=30,
            )
        except requests.RequestException as error:
            return self.fail(f"Unable to reach the e-securemail API: {error}")

        if response.status_code == 401:
            return self.fail("Authentication failed: the SIEM API key is missing, invalid or the domain is disabled")

        if not response.ok:
            return self.fail(f"The e-securemail API answered with status {response.status_code}")

        return True
