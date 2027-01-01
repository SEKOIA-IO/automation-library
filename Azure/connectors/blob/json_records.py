"""Read the blobs holding a single JSON document `{"records": [...]}` to which Azure adds records over time."""

import gzip
import hashlib
import zlib
from abc import ABCMeta, abstractmethod
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, AsyncGenerator

import meteorjson
from azure.storage.blob import BlobProperties
from dateutil.parser import isoparse

from azure_helpers.io import is_gzip_compressed
from connectors.blob.azure_blob import AzureBlobConnector

if TYPE_CHECKING:
    _Base = AzureBlobConnector
else:
    _Base = object

# Blobs never read and modified during this period are listed (the checkpoint is never older)
LOOKBACK = timedelta(hours=1)

# Errors raised when formatting a record that is not in the expected format (missing key, wrong type, invalid time)
INVALID_RECORD_ERRORS = (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError)


def record_checksum(record: Any) -> str:
    """Return the checksum of a record, independent of the order of its keys."""
    return hashlib.sha256(meteorjson.dumps(record, option=meteorjson.OPT_SORT_KEYS)).hexdigest()


def load_records(content: bytes | bytearray) -> list[Any] | None:
    """
    Return the records of a `{"records": [...]}` document (possibly gzip compressed).

    Returns:
        list[Any] | None: None when the content is not a complete document
    """
    try:
        if is_gzip_compressed(bytes(content[:2])):
            document = meteorjson.loads(gzip.decompress(content))
        else:
            try:
                document = meteorjson.loads(content)
            except meteorjson.JSONDecodeError:
                # Azure adds each record just before the final `]}`: the bytes before it never change. When a record
                # was added since the blob was listed, its last 2 bytes (up to the listed size) are the start of the
                # new record: closing the document again gives the records the blob held when it was listed
                document = meteorjson.loads(bytes(content[:-2]) + b"]}")
    except (meteorjson.JSONDecodeError, OSError, EOFError, zlib.error):
        return None

    records = document.get("records", []) if isinstance(document, dict) else None
    return records if isinstance(records, list) else None


class SkippedRecords:
    """The records of a blob that are not in the expected format, reported once per blob."""

    def __init__(self) -> None:
        self.count = 0
        self.first_error: Exception | None = None

    def add(self, error: Exception) -> None:
        self.count += 1
        if self.first_error is None:
            self.first_error = error

    def __str__(self) -> str:
        return f"{self.count} records not in the expected format are skipped (first error: {self.first_error!r})"


class JsonRecordsBlobMixin(_Base, metaclass=ABCMeta):
    """
    Read the blobs holding a single JSON document `{"records": [...]}`, like the `PT1H.json` blobs of Azure resource
    logs: Azure adds each new record just before the final `]}`, so these blobs are neither read by lines nor
    from a byte offset.

    A blob is downloaded and parsed again each time it changes. Its reading state counts the records already
    forwarded and keeps the checksum of the last one, to detect a blob overwritten since.

    Use it with AzureBlobConnector: `class MyConnector(JsonRecordsBlobMixin, AzureBlobConnector)`.
    """

    @abstractmethod
    def format_record(self, record: dict[str, Any]) -> list[str]:
        """
        Return the events of a record.

        A record not in the expected format raises one of INVALID_RECORD_ERRORS (e.g. KeyError): it is skipped.

        Args:
            record: dict[str, Any]

        Returns:
            list[str]:
        """
        raise NotImplementedError

    def record_time(self, record: dict[str, Any]) -> datetime:
        """
        Return the time of a record.

        Args:
            record: dict[str, Any]

        Returns:
            datetime:
        """
        return isoparse(record["time"]).astimezone(timezone.utc)

    def filter_blob_data(self, data: str) -> list[str]:
        """
        Return the events of a whole document.

        Args:
            data: str

        Returns:
            list[str]:
        """
        skipped = SkippedRecords()
        events = [
            event
            for record in meteorjson.loads(data).get("records", [])
            for event in self._format(record, None, skipped)
        ]
        if skipped.count:
            self.log(message=str(skipped), level="warning")

        return events

    def _format(self, record: Any, skip_before: datetime | None, skipped: SkippedRecords) -> list[str]:
        """
        Return the events of a record: none for a record older than `skip_before` or not in the expected format.
        """
        try:
            if skip_before is not None and self.record_time(record) < skip_before:
                return []

            return self.format_record(record)
        except INVALID_RECORD_ERRORS as error:
            skipped.add(error)
            return []

    @staticmethod
    def _new_state(created: str | None, modified: str) -> dict[str, Any]:
        return {
            "created": created,
            "compressed": False,
            "offset": 0,
            "records": 0,
            "checksum": None,
            "last_modified": modified,
        }

    # Key of the context holding the checkpoint at which the connector started saving the reading states of blobs:
    # the previous versions of the connector forwarded the records of the blobs modified before it
    RECORDS_CUTOFF_KEY = "records_cutoff"

    _records_cutoff: datetime | None = None

    async def get_most_recent_blobs(self, lower_bound: datetime) -> AsyncGenerator[BlobProperties, None]:
        """
        Return the blobs modified during the lookback period.

        A blob modified before the checkpoint may not have been read since (e.g. modified on a page of the listing
        already read, while a later page held a more recent blob, so that the checkpoint moved past it): its reading
        state tells whether it is downloaded. A blob without reading state modified before the records cutoff was
        read entirely by a previous version of the connector (or is older than the first run lookback): it is
        skipped.
        """
        records_cutoff = self.last_event_date
        with self.context as cache:
            # First run, or context saved by a previous version of the connector. The cutoff is kept for good: a
            # blob first listed later (e.g. appended after an interrupted cycle) is not forwarded again
            if "blobs" not in cache and self.RECORDS_CUTOFF_KEY not in cache:
                cache[self.RECORDS_CUTOFF_KEY] = records_cutoff.isoformat()
            cutoff = cache.get(self.RECORDS_CUTOFF_KEY)

        self._records_cutoff = isoparse(cutoff) if cutoff else None
        lookback = (datetime.now(timezone.utc) - LOOKBACK).replace(microsecond=0)

        async for blob in super().get_most_recent_blobs(min(lower_bound, lookback)):
            # A blob read since its last modification is not downloaded again (see read_blob), a blob without
            # reading state modified before the records cutoff is skipped
            if (
                blob.name not in self._blob_states
                and self._records_cutoff is not None
                and blob.last_modified < self._records_cutoff
            ):
                continue

            yield blob

    def _first_state(self, blob: BlobProperties, created: str | None, modified: str) -> dict[str, Any]:
        """
        Return the reading state of a blob without one.

        A blob that already existed at the records cutoff (first run, or context saved by a previous version of the
        connector) was probably forwarded in part: its records older than the cutoff are skipped, until it is read
        entirely once. Otherwise, a blob without reading state was never read: all its records are forwarded.
        """
        state = self._new_state(created, modified)

        cutoff = self._records_cutoff
        if cutoff is not None and (blob.creation_time is None or blob.creation_time <= cutoff):
            state["skip_before"] = cutoff.isoformat()

        return state

    async def read_blob(self, blob: BlobProperties) -> AsyncGenerator[tuple[list[str], dict[str, Any] | None], None]:
        """
        Read the records added to a blob since it was last read, by batches, with the reading state to save once
        the batch is forwarded.

        The reading state of a blob holds:
        - `created`: its creation time (a blob created again is read from its start);
        - `records`: the number of its records already forwarded, and `checksum`: the checksum of the last one;
        - `offset` and `last_modified`: its size and modification time when it was last read entirely
          (`offset` stays lower than the size of the blob while records remain to be forwarded, so that the blob is
          listed again);
        - `skip_before`, until the blob is read entirely: its records older than this time are skipped;
        - `compressed`: always false, the blob is always downloaded from its start.

        Args:
            blob: BlobProperties

        Returns:
            AsyncGenerator[tuple[list[str], dict[str, Any] | None], None]:
        """
        if not blob.size:
            return

        created = self._creation_time(blob)
        modified = blob.last_modified.isoformat()
        saved_state = self._blob_states.get(blob.name)

        if saved_state is None:
            state = self._first_state(blob, created, modified)
        elif saved_state.get("created") != created or "records" not in saved_state:
            # The blob was deleted and created again (or its state is not a state of this reader)
            state = self._new_state(created, modified)
        elif saved_state.get("offset") == blob.size and saved_state.get("last_modified") == modified:
            # Already read entirely, and not modified since
            return
        else:
            state = saved_state

        # Download the blob up to its listed size, by chunks
        content = bytearray()
        async for chunk in self._download(blob, 0):
            content += chunk

        # Number of bytes read
        size = len(content)
        records = load_records(content)
        del content

        if records is None:
            if self._is_settled(blob):
                # The blob is no longer modified: its content won't be completed
                self.log(
                    message=f"Blob {blob.name} is not a valid JSON document: it is skipped until it is modified",
                    level="error",
                )
                yield [], {**state, "offset": size, "last_modified": modified}
            else:
                # A commit in progress, during the download or since the blob was listed: retried next cycle
                self.log(
                    message=f"Blob {blob.name} is not a complete JSON document yet: it will be read again",
                    level="warning",
                )
                # A blob without reading state is listed again until it is read (its first state keeps whether
                # it existed before the checkpoint, which moves on meanwhile)
                if state is not saved_state:
                    yield [], state

            return

        # The records already forwarded are not the ones of the blob: it was overwritten
        to_skip = state["records"]
        if to_skip and (len(records) < to_skip or record_checksum(records[to_skip - 1]) != state.get("checksum")):
            self.log(message=f"Blob {blob.name} was overwritten: it is read again from its start", level="info")
            state, to_skip = self._new_state(created, modified), 0

        skip_before = isoparse(state["skip_before"]) if state.get("skip_before") else None
        skipped = SkippedRecords()
        batch: list[str] = []
        for index in range(to_skip, len(records)):
            events = self._format(records[index], skip_before, skipped)

            # The events of a record are never split between two batches
            if batch and len(batch) + len(events) > self.limit_of_events_to_push:
                # The records before this one are forwarded with this batch. The offset and modification time of
                # the last complete read are kept: the blob is read again if the cycle stops before its end
                yield batch, {**state, "records": index, "checksum": record_checksum(records[index - 1])}
                batch = []

            batch.extend(events)

        if skipped.count:
            self.log(message=f"Blob {blob.name}: {skipped}", level="warning")

        yield batch, {
            "created": created,
            "compressed": False,
            "offset": size,
            "records": len(records),
            "checksum": record_checksum(records[-1]) if records else None,
            "last_modified": modified,
        }
