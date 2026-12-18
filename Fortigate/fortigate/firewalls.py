"""Send a request to every configured FortiGate and report the outcome per firewall.

The outcomes never contain the API key, the request headers or the raw request and response bodies,
so that they can be logged and returned as results.
"""

import json
from dataclasses import asdict, dataclass

import requests
from sekoia_automation.action import Action

# Error categories of the HTTP statuses that need an action from the customer
HTTP_ERROR_CATEGORIES = {
    401: "authentication",
    403: "permission",
    404: "not_found",
}


@dataclass
class FirewallOutcome:
    firewall: str
    vdom: str
    success: bool
    error: str | None = None
    status_code: int | None = None

    def describe(self) -> str:
        """A short description of the failure, e.g. `1.2.3.4:443 (VDOM root): not_found (HTTP 404)`"""
        description = f"{self.firewall} (VDOM {self.vdom}): {self.error}"
        if self.status_code is not None:
            description += f" (HTTP {self.status_code})"
        return description


def categorize_error(error: Exception) -> tuple[str, int | None]:
    """Return the category of a request error and its HTTP status code, if any"""
    if isinstance(error, requests.exceptions.HTTPError) and error.response is not None:
        status_code = error.response.status_code
        return HTTP_ERROR_CATEGORIES.get(status_code, "http_error"), status_code
    if isinstance(error, requests.exceptions.Timeout):
        return "timeout", None
    # SSLError is a ConnectionError: check it first
    if isinstance(error, requests.exceptions.SSLError):
        return "certificate_error", None
    if isinstance(error, requests.exceptions.ConnectionError):
        return "connection_error", None
    return f"unexpected_error: {type(error).__name__}", None


def categorize_response_error(response: requests.Response) -> tuple[str, int | None] | None:
    """Return the category and the HTTP status of the error a FortiGate reports in the body of its response,
    if any, e.g. `{"status": "error", "http_status": 404}`. FortiGate gives this status in the body of all its
    answers: don't trust a successful HTTP status alone.
    """
    try:
        body = response.json()
    except ValueError:
        return None
    if not isinstance(body, dict) or body.get("status") != "error":
        return None

    status_code = body.get("http_status")
    if not isinstance(status_code, int):
        return "api_error", response.status_code
    return HTTP_ERROR_CATEGORIES.get(status_code, "api_error"), status_code


class FortigateFirewallsAction(Action):
    """An action applied to every firewall of the module configuration"""

    def request_firewalls(self, method: str, path: str, payload: dict) -> list[FirewallOutcome]:
        """Send the request to every configured firewall, and return the outcome for each of them

        Args:
            method: the HTTP method
            path: the path of the API endpoint, after `/api/v2/cmdb/`
            payload: the body of the request
        """
        outcomes = []
        for firewall in self.module.configuration["firewalls"]:
            base_ip = firewall.get("base_ip")
            base_port = firewall.get("base_port")
            vdom = firewall.get("vdom", "root")
            outcome = FirewallOutcome(firewall=f"{base_ip}:{base_port}", vdom=vdom, success=True)

            try:
                response = requests.request(
                    method,
                    f"https://{base_ip}:{base_port}/api/v2/cmdb/{path}",
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {firewall.get('api_key')}",
                    },
                    params={"vdom": vdom},
                    data=json.dumps(payload),
                    verify=self.module.configuration.get("verify_certificate", False),
                    timeout=10,
                )
                response.raise_for_status()
                response_error = categorize_response_error(response)
            except Exception as error:
                outcome.success = False
                outcome.error, outcome.status_code = categorize_error(error)
            else:
                if response_error is not None:
                    outcome.success = False
                    outcome.error, outcome.status_code = response_error

            outcomes.append(outcome)
        return outcomes

    def report(self, operation: str, outcomes: list[FirewallOutcome]) -> list[dict]:
        """Log the outcome on each firewall, fail the action if no firewall succeeded,
        and return the outcomes as results

        Args:
            operation: what the action does, e.g. `add the IP address 1.2.3.4`
            outcomes: the outcome on each firewall
        """
        for outcome in outcomes:
            if outcome.success:
                self.log(f"Succeeded to {operation} on {outcome.firewall}", level="info", vdom=outcome.vdom)
            else:
                self.log(
                    f"Failed to {operation} on {outcome.firewall}",
                    level="error",
                    vdom=outcome.vdom,
                    error=outcome.error,
                    status_code=outcome.status_code,
                )

        failures = [outcome for outcome in outcomes if not outcome.success]
        if not outcomes:
            self.error(f"Failed to {operation}: no firewall is configured in the module")
        elif len(failures) == len(outcomes):
            details = "; ".join(outcome.describe() for outcome in failures)
            self.error(f"Failed to {operation} on all the firewalls: {details}")
        elif failures:
            details = "; ".join(outcome.describe() for outcome in failures)
            self.log(
                f"Failed to {operation} on {len(failures)} of {len(outcomes)} firewalls: {details}", level="warning"
            )

        return [asdict(outcome) for outcome in outcomes]
