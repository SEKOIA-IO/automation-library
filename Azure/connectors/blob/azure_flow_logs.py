"""Azure Flow Logs connector."""

from typing import Any

import meteorjson

from connectors.blob.azure_blob import AzureBlobConnector
from connectors.blob.json_records import JsonRecordsBlobMixin


class AzureFlowLogsConnector(JsonRecordsBlobMixin, AzureBlobConnector):
    """
    Azure Flow Logs connector.

    Flow logs are `PT1H.json` blobs holding a single document `{"records": [...]}`, to which Azure adds a record
    every few minutes: the blobs are read incrementally by JsonRecordsBlobMixin.
    """

    name = "AzureFlowLogsConnector"

    def format_record(self, record: dict[str, Any]) -> list[str]:
        """
        Format a record: one event per flow tuple.

        Main purpose of this function is to format input data to supported intake format:
            https://learn.microsoft.com/en-us/azure/network-watcher/vnet-flow-logs-overview

        Args:
            record: dict[str, Any]

        Returns:
            list[str]:
        """
        result = {
            "time": self.record_time(record),
            "flowLogVersion": record["flowLogVersion"],
            "flowLogGUID": record["flowLogGUID"],
            "macAddress": record["macAddress"],
            "operationName": record["operationName"],
        }

        return [
            meteorjson.dumps({**result, "aclID": flow["aclID"], "rule": group["rule"], "flow.0": entry}).decode(
                "utf-8"
            )
            for flow in record.get("flowRecords", {}).get("flows", [])
            for group in flow.get("flowGroups", [])
            for entry in group.get("flowTuples", [])
        ]
