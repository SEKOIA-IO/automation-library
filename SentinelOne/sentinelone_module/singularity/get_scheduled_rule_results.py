import asyncio
from typing import Any

import aiohttp
import meteorjson
from gql.transport.exceptions import TransportError
from pydantic import BaseModel

from sentinelone_module.base import SentinelOneAction
from sentinelone_module.helpers import clean_hostname
from sentinelone_module.singularity.client import SentinelOneAPIErrors, SingularityClient


class GetScheduledRuleResultsArguments(BaseModel):
    alert_id: str


class GetScheduledRuleResultsResults(BaseModel):
    rows: list[dict[str, Any]]
    is_truncated: bool


class GetScheduledRuleResultsAction(SentinelOneAction):
    name = "Get scheduled rule results"
    description = "Get the rows returned by the scheduled (PowerQuery) rule that raised an alert"
    results_model = GetScheduledRuleResultsResults

    def run(self, arguments: GetScheduledRuleResultsArguments) -> dict[str, Any] | None:
        alert_id = arguments.alert_id.strip()

        try:
            indicators = asyncio.run(self._get_raw_indicators(alert_id))
        # gql does not wrap the connection errors of aiohttp, nor the timeouts
        except (SentinelOneAPIErrors, TransportError, aiohttp.ClientError, TimeoutError) as error:
            self.error(f"Failed to read the alert {alert_id}: {type(error).__name__}: {error}")
            return None

        if indicators is None:
            self.error(f"The alert {alert_id} was not found")
            return None

        rows: list[dict[str, Any]] = []
        is_truncated = False
        for indicator in indicators:
            # Alerts of other products can have any text here, for example the original log line.
            # The type comes after the rows, so a table that was cut off is known only by its first key
            raw_data = (indicator.get("raw_data") or "").lstrip()
            markers = ('"is_per_row_alert"', '"ScheduledRuleResult"')
            if not raw_data.startswith("{") or not any(marker in raw_data for marker in markers):
                continue

            result = meteorjson.loads(raw_data)
            if result.get("type") != "ScheduledRuleResult":
                continue

            columns = result["table"]["columns"]
            rows.extend(dict(zip(columns, row, strict=True)) for row in result["table"]["rows"])
            is_truncated = is_truncated or result["is_truncated"]

        return {"rows": rows, "is_truncated": is_truncated}

    async def _get_raw_indicators(self, alert_id: str) -> list[dict[str, Any]] | None:
        client = SingularityClient(
            hostname=clean_hostname(self.module.configuration.hostname),
            api_token=self.module.configuration.api_token,
        )

        try:
            # A number is the one the events carry, the API reads alerts by their id
            if alert_id.isdecimal():
                found_id = await client.find_alert_id(alert_id)
                if found_id is None:
                    return None

                return await client.get_raw_indicators(found_id)

            return await client.get_raw_indicators(alert_id)
        finally:
            await client.close()
