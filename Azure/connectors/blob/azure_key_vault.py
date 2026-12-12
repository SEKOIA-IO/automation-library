"""Default Azure Key Vault connector."""

import meteorjson

from connectors.blob import AbstractAzureBlobConnector


class AzureKeyVaultConnector(AbstractAzureBlobConnector):
    """Azure Key Vault connector."""

    name = "AzureKeyVaultConnector"

    def filter_blob_data(self, data: str) -> list[str]:
        """
        Extract key vault events from log message.

        Args:
            data: str

        Returns:
            list[dict[str, Any]]:
        """
        try:
            result = meteorjson.loads(data).get("records", [])
        except meteorjson.JSONDecodeError:
            result = [meteorjson.loads(value) for value in data.split("\n") if value != ""]

        return [meteorjson.dumps(value).decode("utf-8") for value in result]
