"""Default Azure Key Vault connector."""

from codecs import BOM_UTF8
from typing import Any

import meteorjson
from azure.storage.blob import BlobProperties

from connectors.blob.azure_blob import AzureBlobConnector


class AzureKeyVaultConnector(AzureBlobConnector):
    """
    Azure Key Vault connector.

    Key Vault diagnostic logs (`insights-logs-auditevent/.../PT1H.json`) are append blobs in JSON lines.
    Older blobs may hold a single `{"records": [...]}` document on one line.
    The blobs are read incrementally by AzureBlobConnector, and each line is decoded into its events here.
    """

    name = "AzureKeyVaultConnector"

    @staticmethod
    def _events_of(document: Any) -> list[Any]:
        """
        Return the events of a JSON document: its records, the items of a list, or the document itself.
        """
        records = document.get("records") if isinstance(document, dict) else None
        if isinstance(records, list):
            return records

        if isinstance(document, list):
            return document

        return [document]

    @classmethod
    def _serialize(cls, document: Any) -> list[str]:
        return [meteorjson.dumps(event).decode("utf-8") for event in cls._events_of(document)]

    def _parse_line(self, line: bytes, origin: str) -> list[str]:
        """
        Return the events of a line. An empty line has none, an invalid line is skipped with a warning.
        """
        line = line.removeprefix(BOM_UTF8)
        if not line.strip():
            return []

        try:
            document = meteorjson.loads(line)
        except meteorjson.JSONDecodeError as error:  # also raised on invalid UTF-8
            self.log(
                message=f"{origin}: a line of {len(line)} bytes is not valid JSON ({error}), it is skipped",
                level="warning",
            )
            return []

        return self._serialize(document)

    def _is_last_line_complete(self, line: bytes | None, blob: BlobProperties) -> bool:
        """
        Tell if the last line of a blob, without a trailing newline, is a complete event (a BOM is ignored).
        """
        return super()._is_last_line_complete(line.removeprefix(BOM_UTF8) if line is not None else None, blob)

    def _decode(self, line: bytes | None, size: int, blob: BlobProperties) -> list[str]:
        """
        Return the Key Vault events of a line of a blob.
        """
        # Line longer than MAX_LINE_SIZE
        if line is None:
            return super()._decode(line, size, blob)

        return self._parse_line(line, f"Blob {blob.name}")

    def filter_blob_data(self, data: str) -> list[str]:
        """
        Extract the Key Vault events of a whole blob (kept for compatibility: the blobs are read line by line).

        A blob holding a single JSON document gives the events of this document,
        otherwise each line gives its events, and the invalid lines are skipped.

        Args:
            data: str

        Returns:
            list[str]:
        """
        content = data.encode("utf-8", errors="replace").removeprefix(BOM_UTF8)
        try:
            return self._serialize(meteorjson.loads(content))
        except meteorjson.JSONDecodeError:
            return [event for line in content.split(b"\n") for event in self._parse_line(line, "Blob data")]
