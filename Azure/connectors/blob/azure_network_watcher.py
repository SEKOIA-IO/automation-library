"""Azure Network Watcher (NSG flow logs) connector."""

from datetime import timezone

import meteorjson
from dateutil.parser import isoparse

from connectors.blob import AbstractAzureBlobConnector


class AzureNetworkWatcherConnector(AbstractAzureBlobConnector):
    """Azure Network Watcher connector."""

    name = "AzureNetworkWatcherConnector"

    def filter_blob_data(self, data: str) -> list[str]:
        """
        Format blob data.

        Main purpose of this function is to format input data to supported intake format:
            https://learn.microsoft.com/en-us/azure/network-watcher/vnet-flow-logs-overview

        Args:
            data: dict[Any, Any]
            time_filter: datetime | None

        Returns:
            list[dict[Any, Any]]:
        """
        modified_result = []
        time_filter = self.last_event_date
        for line in meteorjson.loads(data).get("records", []):
            line_time = isoparse(line["time"]).astimezone(timezone.utc)

            # If the record is too old, ignore it.
            if time_filter and line_time < time_filter:
                continue

            result = {
                "macAddress": line["macAddress"],
                "operationName": line["operationName"],
                "resourceId": line["resourceId"],
                "time": line["time"],
            }

            # One event per flow tuple, attributed to the network interface of its flow
            for property_flow in line.get("properties", {}).get("flows", []):
                for flow in property_flow.get("flows", []):
                    mac_address = flow.get("mac") or line["macAddress"]
                    for flow_tuple in flow.get("flowTuples", []):
                        modified_result.append(
                            {
                                **result,
                                "macAddress": mac_address,
                                "rule": property_flow["rule"],
                                "flow.0": flow_tuple,
                            }
                        )

        return [meteorjson.dumps(value).decode("utf-8") for value in modified_result]
