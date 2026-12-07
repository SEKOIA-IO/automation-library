"""Connectors relates to Azure Blob Storage."""

import asyncio
import os
import time
from abc import ABCMeta
from datetime import datetime, timedelta, timezone
from gzip import BadGzipFile, decompress
from typing import Any, AsyncGenerator, Optional

import aiofiles
import aiohttp
from azure.core.exceptions import AzureError, ResourceNotFoundError
from azure.storage.blob import BlobProperties
from dateutil.parser import isoparse
from loguru import logger
from pydantic import Field
from sekoia_automation.aio.connector import AsyncConnector
from sekoia_automation.aio.helpers.files.utils import delete_file
from sekoia_automation.connector import DefaultConnectorConfiguration
from sekoia_automation.module import Module
from sekoia_automation.storage import PersistentJSON

from azure_helpers.io import is_gzip_compressed
from azure_helpers.storage import AzureBlobStorageConfig, AzureBlobStorageWrapper
from connectors.metrics import EVENTS_LAG, FORWARD_EVENTS_DURATION, OUTCOMING_EVENTS

# How long the reading state of a blob is kept after its last modification
BLOB_STATE_RETENTION = timedelta(days=7)

# Errors raised while reading a blob that may not happen again: they fail the cycle, retried after a pause,
# instead of skipping the blob (`BadGzipFile` is an `OSError` but comes from the content of the blob). A
# MemoryError is not caused by the content of the blob either: skipping the blob would lose its events
TRANSIENT_ERRORS: tuple[type[Exception], ...] = (AzureError, aiohttp.ClientError, OSError, MemoryError)


class AzureBlobConnectorConfig(DefaultConnectorConfiguration):
    """Connector configuration."""

    container_name: str
    account_name: str
    account_key: str = Field(secret=True)
    frequency: int = 60


class AbstractAzureBlobConnector(AsyncConnector, metaclass=ABCMeta):
    """"""

    module: Module
    configuration: AzureBlobConnectorConfig

    _azure_blob_storage_wrapper: AzureBlobStorageWrapper | None = None

    def __init__(self, *args: Any, **kwargs: Optional[Any]) -> None:
        """Init AzureBlobConnector."""

        super().__init__(*args, **kwargs)
        self.context = PersistentJSON("context.json", self._data_path)
        self.limit_of_events_to_push = int(os.getenv("AZURE_BATCH_SIZE", 1000))

    def azure_blob_wrapper(self) -> AzureBlobStorageWrapper:
        """
        Get Azure blob wrapper.

        Returns:
            AzureBlobStorageWrapper:
        """
        if not self._azure_blob_storage_wrapper:
            config = AzureBlobStorageConfig(**self.configuration.dict(exclude_unset=True, exclude_none=True))
            self._azure_blob_storage_wrapper = AzureBlobStorageWrapper(config)

        return self._azure_blob_storage_wrapper

    def filter_blob_data(self, data: str) -> list[str]:
        """
        Abstract method to filter or format blob data. Input is a decoded blob string.

        Args:
            data: str

        Returns:
            list[dict[str, Any]]:
        """
        raise NotImplementedError

    @property
    def last_event_date(self) -> datetime:
        """
        Get last event date.

        Returns:
            datetime:
        """
        now = datetime.now(timezone.utc)
        one_hour_ago = (now - timedelta(hours=1)).replace(microsecond=0)

        with self.context as cache:
            last_event_date_str = cache.get("last_event_date")

            # If undefined, retrieve events from the last 1 hour
            if last_event_date_str is None:
                return one_hour_ago

            # Parse the most recent date seen
            last_event_date = isoparse(last_event_date_str).replace(microsecond=0)

            # We don't retrieve messages older than 1 hour
            if last_event_date < one_hour_ago:
                return one_hour_ago

            return last_event_date

    async def get_most_recent_blobs(self, lower_bound: datetime) -> AsyncGenerator[BlobProperties, None]:
        """
        Return the list of blobs, more recent than lower_bound.

        Args:
            lower_bound: datetime

        Returns:
            AsyncGenerator[BlobProperties, None]
        """
        async for blob in self.azure_blob_wrapper().list_blobs():
            if blob.last_modified > lower_bound:
                yield blob

    def get_blob_states(self) -> dict[str, dict[str, Any]]:
        """
        Get the reading state saved for each blob (used by connectors that read blobs incrementally).

        Returns:
            dict[str, dict[str, Any]]:
        """
        with self.context as cache:
            return dict(cache.get("blobs") or {})

    async def read_blob(self, blob: BlobProperties) -> AsyncGenerator[tuple[list[str], dict[str, Any] | None], None]:
        """
        Read the events of a blob.

        Args:
            blob: BlobProperties

        Returns:
            AsyncGenerator[tuple[list[str], dict[str, Any] | None], None]:
        """
        file, content = await self.azure_blob_wrapper().download_blob(blob.name, download=True)

        # process the downloaded blob
        if file:
            try:
                async with aiofiles.open(file, "rb") as file_data:
                    file_content = await file_data.read()

                if is_gzip_compressed(file_content):
                    file_content = decompress(file_content)

                yield self.filter_blob_data(file_content.decode("utf-8")), None
            finally:
                await delete_file(file)

        # process the content of the blob
        if content:
            yield self.filter_blob_data(content.decode("utf-8")), None

    def save_blob_states(self, states: dict[str, dict[str, Any]]) -> None:
        """
        Save the reading state of blobs.

        Args:
            states: dict[str, dict[str, Any]]
        """
        with self.context as cache:
            cache["blobs"] = {**(cache.get("blobs") or {}), **states}

    def forget_old_blob_states(self, keep: set[str]) -> None:
        """
        Forget the reading state of the blobs not modified for BLOB_STATE_RETENTION, except the blobs in `keep`.

        A blob appended after its state is forgotten is forwarded again from its start.

        Args:
            keep: set[str]
        """
        oldest = datetime.now(timezone.utc) - BLOB_STATE_RETENTION

        with self.context as cache:
            cache["blobs"] = {
                name: state
                for name, state in (cache.get("blobs") or {}).items()
                if name in keep or isoparse(state["last_modified"]) >= oldest
            }

    async def _read_blob_or_skip(
        self, blob: BlobProperties
    ) -> AsyncGenerator[tuple[list[str], dict[str, Any] | None], None]:
        """
        Read the events of a blob, like `read_blob`. A blob whose content can't be decoded or parsed, or that was
        deleted, is skipped with a log, instead of failing every cycle and blocking the other blobs: the batches read
        before the error are kept. A network or service error (TRANSIENT_ERRORS) still fails the cycle.

        Only the errors raised while reading the blob are caught: an error raised by the caller while a batch is
        being handled (a failed push) is not thrown into this generator and still fails the cycle.

        Args:
            blob: BlobProperties

        Returns:
            AsyncGenerator[tuple[list[str], dict[str, Any] | None], None]:
        """
        try:
            async for events, state in self.read_blob(blob):
                yield events, state
        except ResourceNotFoundError:
            # Deleted since it was listed (e.g. by a lifecycle policy)
            self.log(message=f"The blob {blob.name} no longer exists, it is skipped", level="warning")
        except Exception as error:
            # A network, throttling or service error may not happen again, while skipping the blob would lose its
            # events if it is not modified anymore: the cycle fails and is retried after a pause
            if isinstance(error, TRANSIENT_ERRORS) and not isinstance(error, BadGzipFile):
                raise

            # The content can't be decoded or parsed: it would fail every cycle
            self.log(
                message=f"Failed to read the blob {blob.name}, it is skipped: {type(error).__name__}: {error}",
                level="error",
            )

    def _set_events_lag(self, newest_event_date: datetime | None) -> None:
        """
        Report the events lag of a successful cycle: the time elapsed since the newest event forwarded,
        or 0 when nothing was forwarded.

        The records have no generic timestamp: the date of the newest event is the last modification date of the
        most recent blob that produced events in the cycle.

        `azure_blob_storage` may report 0 while it waits for a last line without trailing newline to settle: this
        line is only forwarded once its blob is no longer modified (`SETTLED_DELAY`, 5 minutes).

        Args:
            newest_event_date: datetime | None
        """
        lag = 0
        if newest_event_date is not None:
            lag = max(0, int((datetime.now(timezone.utc) - newest_event_date).total_seconds()))

        EVENTS_LAG.labels(intake_key=self.configuration.intake_key).set(lag)

    async def get_azure_blob_data(self) -> int:
        """
        Forward Azure Blob Storage data to the intake, and report the events lag once the cycle succeeded.

        Returns:
            int: number of events forwarded
        """
        _last_modified_date = self.last_event_date

        # Get the blobs more recent than _last_modified_date
        logger.info(
            "From blobs from {lower_bound}",
            lower_bound=_last_modified_date.isoformat(),
        )

        records: list[str] = []
        forwarded = 0
        # Reading states of the blobs whose events are in `records`, saved once the records are forwarded
        states: dict[str, dict[str, Any]] = {}
        # Last modification date of the most recent blob that produced events, for the events lag.
        # Not `_last_modified_date`: it also advances for the blobs without events
        newest_event_date: datetime | None = None

        async def forward_records() -> None:
            nonlocal records, states, forwarded
            if records:
                forwarded += len(await self.push_data_to_intakes(events=records))
            if states:
                self.save_blob_states(states)

            records = []
            states = {}

        # For each blob
        async for blob in self.get_most_recent_blobs(_last_modified_date):
            logger.info(
                "Process blob {name} modified at {modified_at}",
                name=blob.name,
                modified_at=blob.last_modified.isoformat(),
            )
            # Save the most recent date seen
            if _last_modified_date is None or blob.last_modified > _last_modified_date:
                _last_modified_date = blob.last_modified

            async for events, state in self._read_blob_or_skip(blob):
                records.extend(events)
                if state is not None:
                    states[blob.name] = state

                if events and (newest_event_date is None or blob.last_modified > newest_event_date):
                    newest_event_date = blob.last_modified

                # Push the events if exceed the defined threshold
                if len(records) >= self.limit_of_events_to_push:
                    await forward_records()

        # Push the remaining events
        await forward_records()

        with self.context as cache:
            logger.info(
                "New last event date now is {last_event_date}",
                last_event_date=_last_modified_date.isoformat(),
            )

            cache["last_event_date"] = _last_modified_date.isoformat()

        # The cycle succeeded (a failed cycle leaves the lag unchanged)
        self._set_events_lag(newest_event_date if forwarded > 0 else None)

        return forwarded

    def run(self) -> None:  # pragma: no cover
        """Runs Azure Blob Storage."""
        while self.running:
            try:
                loop = asyncio.get_event_loop()

                while self.running:
                    processing_start = time.time()
                    forwarded: int = loop.run_until_complete(self.get_azure_blob_data())
                    processing_end = time.time()
                    OUTCOMING_EVENTS.labels(intake_key=self.configuration.intake_key).inc(forwarded)

                    logger.info(
                        "Processing took {processing_time} seconds",
                        processing_time=(processing_end - processing_start),
                    )

                    FORWARD_EVENTS_DURATION.labels(intake_key=self.configuration.intake_key).observe(
                        processing_end - processing_start
                    )

                    if forwarded > 0:
                        self.log(message="Pushed {0} records".format(forwarded), level="info")
                    else:
                        self.log(message="No records to forward", level="info")
                        time.sleep(self.configuration.frequency)

            except Exception as error:
                # Logged as an error to the API too. The failed cycle is retried after a pause, not in a busy loop
                self.log_exception(error, message="Failed to collect the Azure blobs")
                time.sleep(self.configuration.frequency)
