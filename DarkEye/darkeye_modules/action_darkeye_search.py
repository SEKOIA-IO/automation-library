from typing import Any

from sekoia_automation.action import Action

from darkeye_modules.client import DarkEyeClient

DEFAULT_MAX_RECORDS = 100
MAX_RECORDS_LIMIT = 500


class DarkEyeSearchAction(Action):
    """Base action: look up one email or domain in every configured DarkEye product."""

    kind = ""
    argument = ""

    def run(self, arguments: dict[str, Any]) -> dict[str, Any] | None:
        configuration = self.module.configuration or {}
        client = DarkEyeClient(
            hibr_api_key=configuration.get("hibr_api_key"),
            breach_house_api_key=configuration.get("breach_house_api_key"),
        )
        if not client.configured_products:
            self.error("Set at least one API key in the module configuration: HaveIBeenRansom or Breach House")
            return None

        max_records = arguments.get("max_records", DEFAULT_MAX_RECORDS)
        if (
            isinstance(max_records, bool)
            or not isinstance(max_records, int)
            or not 1 <= max_records <= MAX_RECORDS_LIMIT
        ):
            self.error(f"max_records must be an integer between 1 and {MAX_RECORDS_LIMIT}")
            return None
        client.max_records = max_records

        try:
            result = client.search(arguments.get(self.argument), self.kind)
        except ValueError as error:
            self.error(f"Invalid {self.argument}: {error}")
            return None

        errors = [{"product": product, "error": message} for product, message in result.errors]
        for item in errors:
            self.log(f"DarkEye {item['product']} lookup failed: {item['error']}", level="warning")
        if not result.products:
            self.error("Every configured DarkEye product failed: " + "; ".join(f"{p}: {m}" for p, m in result.errors))
            return None

        return {
            "query": result.query,
            "type": self.kind,
            "products": result.products,
            "errors": errors,
            "truncated": result.truncated,
            "total": len(result.records),
            "records": result.records,
        }


class DarkEyeSearchDomainAction(DarkEyeSearchAction):
    """Look up a domain in HaveIBeenRansom and Breach House."""

    kind = "domain"
    argument = "domain"


class DarkEyeSearchEmailAction(DarkEyeSearchAction):
    """Look up an email address in HaveIBeenRansom and Breach House."""

    kind = "email"
    argument = "email"
