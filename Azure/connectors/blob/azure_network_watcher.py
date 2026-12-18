"""Azure Network Watcher (NSG flow logs) connector."""

from typing import Any

import meteorjson

from connectors.blob.azure_blob import AzureBlobConnector
from connectors.blob.json_records import JsonRecordsBlobMixin


class AzureNetworkWatcherConnector(JsonRecordsBlobMixin, AzureBlobConnector):
    """
    Azure Network Watcher connector.

    NSG flow logs are `PT1H.json` blobs holding a single document `{"records": [...]}`, to which Azure adds a record
    every minute: the blobs are read incrementally by JsonRecordsBlobMixin.
    """

    name = "AzureNetworkWatcherConnector"

    def format_record(self, record: dict[str, Any]) -> list[str]:
        """
        Format a record: one event per flow tuple, attributed to the network interface of its flow.

        Main purpose of this function is to format input data to supported intake format:
            https://learn.microsoft.com/en-us/azure/network-watcher/nsg-flow-logs-overview

        Args:
            record: dict[str, Any]

        Returns:
            list[str]:
        """
        # A record with an invalid time is skipped (the event keeps the time as written by Azure)
        self.record_time(record)

        result = {
            "macAddress": record["macAddress"],
            "operationName": record["operationName"],
            "resourceId": record["resourceId"],
            "time": record["time"],
        }

        return [
            meteorjson.dumps(
                {
                    **result,
                    "macAddress": flow.get("mac") or record["macAddress"],
                    "rule": property_flow["rule"],
                    "flow.0": flow_tuple,
                }
            ).decode("utf-8")
            for property_flow in record.get("properties", {}).get("flows", [])
            for flow in property_flow.get("flows", [])
            for flow_tuple in flow.get("flowTuples", [])
        ]
