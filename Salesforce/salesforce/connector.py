"""Contains connector, configuration and module."""

import asyncio
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import meteorjson
from cachetools import Cache, LRUCache
from dateutil.parser import isoparse
from loguru import logger
from sekoia_automation.aio.connector import AsyncConnector
from sekoia_automation.connector import DefaultConnectorConfiguration
from sekoia_automation.storage import PersistentJSON

from client.http_client import LogType, SalesforceHttpClient
from client.schemas.log_file import EventLogFile
from client.token_refresher import RefreshTokenException
from salesforce import SalesforceModule
from salesforce.metrics import FORWARD_EVENTS_DURATION, OUTCOMING_EVENTS
from salesforce.timestepper import TimeStepper
from utils.file_utils import csv_file_as_rows


class SalesforceConnectorConfig(DefaultConnectorConfiguration):
    """SalesforceConnector configuration."""

    frequency: int = 600
    initial_hours_ago: int = 6
    timedelta: int = 15
    fetch_daily_logs: bool = False

    @property
    def log_type(self) -> LogType | None:
        """Get log type."""
        return None if self.fetch_daily_logs else LogType.HOURLY


class SalesforceConnector(AsyncConnector):
    """
    SalesforceConnector class to work with salesforce events.

    Progress is stored in `context.json`:
    - `last_event_date`: end of the last fully processed time window
    - `processed_log_files`: ids of the most recently processed log files (bounded LRU)
    - `window_processed_log_files`: ids of every log file fully forwarded in the current window,
      reset when the window completes
    - `log_file_progress`: `{log_file_id: offset}`, number of rows already forwarded for each log file of the
      current window interrupted before its end, reset when the window completes
    """

    name = "SalesforceConnector"

    module: SalesforceModule
    configuration: SalesforceConnectorConfig

    _salesforce_client: SalesforceHttpClient | None = None
    _stepper: TimeStepper | None = None

    # Maximum history limit for recovery (in days)
    MAX_HISTORY_DAYS = 30

    # LRU cache size for processed log file IDs
    # 100 is more then enough because we persist log file ids and not event ids itself
    LOG_FILE_CACHE_SIZE = 100

    # Log files are downloaded to a temporary file by chunks of CHUNK_SIZE bytes,
    # then read row by row and forwarded by batches of PUSH_BATCH_SIZE rows
    CHUNK_SIZE_DEFAULT = 1024 * 1024  # 1MB
    PUSH_BATCH_SIZE_DEFAULT = 10_000

    # Exponential backoff after an error in the run loop
    BACKOFF_INITIAL_SECONDS = 5
    BACKOFF_MAX_SECONDS = 300

    def __init__(self, *args: Any, **kwargs: Optional[Any]) -> None:
        """Init SalesforceConnector."""
        super().__init__(*args, **kwargs)
        self.context = PersistentJSON("context.json", self._data_path)

        log_file_cache_size = int(os.getenv("LOG_FILE_CACHE_SIZE", self.LOG_FILE_CACHE_SIZE))
        self.log_file_cache: Cache[str, bool] = self._load_log_file_cache(log_file_cache_size)
        self.window_log_files: set[str]
        self._log_file_progress: dict[str, int]
        self.window_log_files, self._log_file_progress = self._load_window_state()

        # A chunk size of 0 would read an empty chunk and end the download of every log file at once
        self.chunk_size = max(1, int(os.getenv("CHUNK_SIZE", self.CHUNK_SIZE_DEFAULT)))
        self.push_batch_size = max(1, int(os.getenv("PUSH_BATCH_SIZE", self.PUSH_BATCH_SIZE_DEFAULT)))

        self._consecutive_errors = 0

    @property
    def stepper(self) -> TimeStepper:
        """
        Get or create the timestepper.

        Recovers from cache if available, otherwise creates new with hours_ago lookback.
        The instance is cached to prevent recreation on each access.

        Returns:
            TimeStepper instance
        """
        if self._stepper is not None:
            return self._stepper

        with self.context as cache:
            most_recent_date_str = cache.get("last_event_date")

        if most_recent_date_str is None:
            self._stepper = TimeStepper.create(
                self,
                self.configuration.frequency,
                self.configuration.timedelta,
                self.configuration.initial_hours_ago,
            )

            # Persist the start of the first window: if the connector restarts before completing it, it resumes
            # this window instead of computing a new one from the current time, which would skip the files between.
            with self.context as cache:
                cache["last_event_date"] = self._stepper.start.isoformat()

            return self._stepper

        # Parse the most recent requested date
        most_recent_date = isoparse(most_recent_date_str)

        # Enforce maximum history limit
        now = datetime.now(timezone.utc)
        max_history_date = now - timedelta(days=self.MAX_HISTORY_DAYS)
        if most_recent_date < max_history_date:
            most_recent_date = max_history_date

        self._stepper = TimeStepper.create_from_time(
            self,
            most_recent_date,
            self.configuration.frequency,
            self.configuration.timedelta,
        )
        return self._stepper

    def update_stepper(self, recent_date: datetime) -> None:
        """
        Save the end of a fully processed window and reset the per-window state.

        Both are written in the same transaction: the checkpoint never moves without the reset, and the per-window
        ids are never dropped before the checkpoint moves.

        Args:
            recent_date: End datetime of the last processed window
        """
        with self.context as cache:
            cache["last_event_date"] = recent_date.isoformat()
            cache["processed_log_files"] = list(self.log_file_cache.keys())
            cache["window_processed_log_files"] = []
            cache.pop("log_file_progress", None)

        self.window_log_files.clear()
        self._log_file_progress = {}

    def _load_log_file_cache(self, cache_size: int = 100) -> Cache[str, bool]:
        """
        Load log file IDs from persistent storage into LRU cache.

        Returns:
            LRUCache with previously processed log file IDs
        """
        result: Cache[str, bool] = LRUCache(maxsize=cache_size)

        with self.context as cache:
            log_file_ids = cache.get("processed_log_files", [])

        # Ids are persisted from the least to the most recently processed.
        # Insert them in this order so the latest files are the last ones to be evicted.
        for log_file_id in log_file_ids:
            result[log_file_id] = True

        return result

    def _load_window_state(self) -> tuple[set[str], dict[str, int]]:
        """
        Load the state of the current window: the ids of the log files already forwarded in it and the progress of
        the log files interrupted before their end.

        Both are kept in memory afterwards: every `with self.context` writes the whole file back to the storage
        (S3 in production), so the context is only opened to change it.

        Returns:
            set of log file ids, number of rows already forwarded per log file id
        """
        with self.context as cache:
            window_log_files = set(cache.get("window_processed_log_files", []))
            progress = cache.get("log_file_progress") or {}

        return window_log_files, {str(log_file_id): int(offset) for log_file_id, offset in progress.items()}

    def _save_log_file_cache(self) -> None:
        """Persist the processed log file ids and the progress of the log files still in progress."""
        with self.context as cache:
            cache["processed_log_files"] = list(self.log_file_cache.keys())
            cache["window_processed_log_files"] = sorted(self.window_log_files)
            if self._log_file_progress:
                cache["log_file_progress"] = dict(self._log_file_progress)
            else:
                cache.pop("log_file_progress", None)

    def get_log_file_offset(self, log_file_id: str) -> int:
        """
        Get the number of rows of a log file already forwarded by a previous, interrupted, run.

        Args:
            log_file_id: The Salesforce log file ID

        Returns:
            Number of rows to skip
        """
        return self._log_file_progress.get(log_file_id, 0)

    def save_log_file_offset(self, log_file_id: str, offset: int) -> None:
        """
        Persist the number of rows of a log file already forwarded.

        The progress is kept per log file: Salesforce does not guarantee the order of the log files, so after a
        restart another log file of the window can be forwarded before the interrupted one resumes.

        Args:
            log_file_id: The Salesforce log file ID
            offset: Number of rows forwarded since the beginning of the file
        """
        self._log_file_progress[log_file_id] = offset

        with self.context as cache:
            cache["log_file_progress"] = dict(self._log_file_progress)

    def is_log_file_processed(self, log_file_id: str) -> bool:
        """
        Check if a log file has already been processed.

        Args:
            log_file_id: The Salesforce log file ID

        Returns:
            True if the log file was already processed
        """
        return log_file_id in self.log_file_cache or log_file_id in self.window_log_files

    def mark_log_file_processed(self, log_file_id: str) -> None:
        """
        Mark a log file as processed and persist it, so it is not forwarded again after a restart.

        Args:
            log_file_id: The Salesforce log file ID
        """
        self.log_file_cache[log_file_id] = True
        self.window_log_files.add(log_file_id)
        self._log_file_progress.pop(log_file_id, None)
        self._save_log_file_cache()

    @property
    def salesforce_client(self) -> SalesforceHttpClient:
        """
        Get salesforce client.

        Returns:
            SalesforceHttpClient:
        """
        if self._salesforce_client is not None:
            return self._salesforce_client

        self._salesforce_client = SalesforceHttpClient(
            client_id=self.module.configuration.client_id,
            client_secret=self.module.configuration.client_secret,
            base_url=str(self.module.configuration.base_url),
            rate_limiter=self.module.configuration.rate_limiter,
        )

        return self._salesforce_client

    async def get_salesforce_events(self, start: datetime, end: datetime) -> int:
        """
        Process salesforce events for a specific time window.

        Args:
            start: Start of time window (exclusive)
            end: End of time window (inclusive)

        Returns:
            Number of events pushed to intake
        """
        log_files = await self.salesforce_client.get_log_files(
            start_from=start,
            end_at=end,
            log_type=self.configuration.log_type,
        )

        logger.info(
            "Found {count} log files to process for window {start} to {end}",
            count=len(log_files.records),
            start=start.isoformat(),
            end=end.isoformat(),
        )

        result = 0

        for log_file in log_files.records:
            # Check if already processed
            if self.is_log_file_processed(log_file.Id):
                logger.info(
                    "Skipping already processed log file {log_file_id}",
                    log_file_id=log_file.Id,
                )
                continue

            result += await self.forward_log_file(log_file)

        return result

    async def forward_log_file(self, log_file: EventLogFile) -> int:
        """
        Forward the events of a log file to the intake.

        The file is downloaded to a temporary file, read row by row and forwarded by batches of `push_batch_size`
        rows, so memory usage does not depend on the file size. The number of forwarded rows is persisted after
        each batch: an interrupted file resumes after its last forwarded batch. The content of an EventLogFile never
        changes for a given Id, so this offset stays valid between runs.

        Args:
            log_file: The Salesforce log file

        Returns:
            Number of events pushed to intake
        """
        offset = self.get_log_file_offset(log_file.Id)
        if offset > 0:
            logger.info(
                "Resume log file {log_file_id} after {offset} already forwarded records",
                log_file_id=log_file.Id,
                offset=offset,
            )

        forwarded = 0
        row_number = 0
        batch: list[str] = []

        async with self.salesforce_client.download_log_file(log_file, chunk_size=self.chunk_size) as csv_path:
            async for row in csv_file_as_rows(csv_path):
                row_number += 1
                if row_number <= offset:
                    continue

                batch.append(meteorjson.dumps(row).decode("utf-8"))

                if len(batch) >= self.push_batch_size:
                    forwarded += await self._push_batch(batch)
                    self.save_log_file_offset(log_file.Id, row_number)
                    batch = []

            if batch:
                forwarded += await self._push_batch(batch)

            self.mark_log_file_processed(log_file.Id)

        logger.info(
            "Finished processing log file {log_file_id}. Total records: {count}",
            log_file_id=log_file.Id,
            count=forwarded,
        )

        return forwarded

    async def _push_batch(self, events: list[str]) -> int:
        """
        Push a batch of events to the intake.

        Args:
            events: serialized events

        Returns:
            Number of events pushed to intake
        """
        message_ids = await self.push_data_to_intakes(events)
        OUTCOMING_EVENTS.labels(intake_key=self.configuration.intake_key).inc(len(message_ids))

        return len(message_ids)

    def _backoff_delay(self) -> float:
        """
        Get the delay before the next attempt after consecutive errors.

        Returns:
            Delay in seconds, doubled after each consecutive error and capped to BACKOFF_MAX_SECONDS
        """
        exponent = min(max(self._consecutive_errors - 1, 0), 16)

        return float(min(self.BACKOFF_INITIAL_SECONDS * 2**exponent, self.BACKOFF_MAX_SECONDS))

    async def _backoff(self) -> None:
        """Wait before the next attempt after an error. Stops waiting as soon as the connector stops."""
        self._consecutive_errors += 1
        delay = self._backoff_delay()

        logger.info(
            "Retry in {delay} seconds after {count} consecutive errors",
            delay=delay,
            count=self._consecutive_errors,
        )

        remaining = delay
        while remaining > 0 and self.running:
            step = min(1.0, remaining)
            await asyncio.sleep(step)
            remaining -= step

    async def async_run(self) -> None:  # pragma: no cover
        """Runs Salesforce connector with timestepper asynchronously."""
        while self.running:
            try:
                for start, end in self.stepper.ranges():
                    if not self.running:
                        break

                    if self.stepper.sleep_duration > 0:
                        await asyncio.sleep(self.stepper.sleep_duration)

                    processing_start = time.time()

                    forwarded_events = await self.get_salesforce_events(start, end)

                    processing_end = time.time()

                    log_message = "No records to forward"
                    if forwarded_events > 0:
                        log_message = f"Pushed {forwarded_events} records"

                    logger.info(log_message)
                    self.log(message=log_message, level="info")

                    batch_duration = processing_end - processing_start
                    FORWARD_EVENTS_DURATION.labels(intake_key=self.configuration.intake_key).observe(batch_duration)

                    # The window is complete: move the checkpoint forward
                    self.update_stepper(end)
                    self._consecutive_errors = 0

            except RefreshTokenException as error:
                logger.error("Error while running Salesforce", error=error)
                self.log(message="Using refresh token failed. Please check the credentials", level="critical")
                await self._backoff()

            except Exception as error:
                logger.error("Error while running Salesforce", error=error)
                self.log_exception(error, message="Failed to forward events")
                await self._backoff()

        if self._session:
            await self._session.close()

        await self.on_shutdown()

    def run(self) -> None:  # pragma: no cover
        """Runs Salesforce connector."""
        loop = asyncio.get_event_loop()
        loop.run_until_complete(self.async_run())
