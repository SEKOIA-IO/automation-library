"""Contains connector, configuration and module."""

import asyncio
import hashlib
import time
from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from typing import Any

import meteorjson
from aiolimiter import AsyncLimiter
from dateutil.parser import isoparse
from loguru import logger
from sekoia_automation.aio.connector import AsyncConnector
from sekoia_automation.connector import DefaultConnectorConfiguration
from sekoia_automation.storage import PersistentJSON
from yarl import URL

from client.http_client import SECONDS_PER_DAY, SECONDS_PER_MINUTE, EpoEventsPage, TrellixHttpClient, to_utc
from client.schemas.attributes.epo_events import EpoEventAttributes
from client.schemas.trellix_response import TrellixResponse
from connectors import TrellixModule
from connectors.metrics import EVENTS_LAG, FORWARD_EVENTS_DURATION, OUTCOMING_EVENTS

# Soft bound on the number of pages read in one run (see `get_trellix_epo_events`)
MAX_PAGES_PER_RUN = 100


class TrellixEpoConnectorConfig(DefaultConnectorConfiguration):
    """TellixEpoConnector configuration."""

    frequency: int = 300
    ratelimit_per_minute: int = 60
    ratelimit_per_day: int = 2000
    records_per_request: int = 100
    # Minutes before the most recent forwarded event during which late events are still collected
    timeshift: int = 0


class TrellixEpoConnector(AsyncConnector):
    """TrellixEpoConnector class to work with EDR events."""

    name = "TrellixEpoConnector"

    module: TrellixModule
    configuration: TrellixEpoConnectorConfig

    _trellix_client: TrellixHttpClient | None = None

    def __init__(self, *args: Any, **kwargs: Any | None) -> None:
        """Init TrellixEpoConnector."""

        super().__init__(*args, **kwargs)
        self.context = PersistentJSON("context.json", self._data_path)

    @property
    def last_event_date(self) -> datetime:
        """
        Get last event date.

        Returns:
            datetime:
        """
        now = datetime.now(UTC)
        one_week_ago = (now - timedelta(days=7)).replace(microsecond=0)

        with self.context as cache:
            last_event_date_str = cache.get("last_event_date")

            # If undefined, retrieve events from the last 7 days
            if last_event_date_str is None:
                return one_week_ago

            # Parse the most recent date seen, as an aware UTC datetime (a legacy naive value is UTC)
            last_event_date: datetime = to_utc(isoparse(last_event_date_str))

            # We don't retrieve messages older than one week
            if last_event_date < one_week_ago:
                return one_week_ago

            return last_event_date

    @property
    def trellix_client(self) -> TrellixHttpClient:
        """
        Get trellix client.

        Returns:
            TrellixHttpClient:
        """
        if self._trellix_client is not None:
            return self._trellix_client

        rate_limiter = AsyncLimiter(self.configuration.ratelimit_per_minute, time_period=SECONDS_PER_MINUTE)
        daily_rate_limiter = AsyncLimiter(self.configuration.ratelimit_per_day, time_period=SECONDS_PER_DAY)

        self._trellix_client = TrellixHttpClient(
            client_id=self.module.configuration.client_id,
            client_secret=self.module.configuration.client_secret,
            api_key=self.module.configuration.api_key,
            auth_url=str(self.module.configuration.auth_url).rstrip("/"),
            base_url=str(self.module.configuration.base_url).rstrip("/"),
            rate_limiter=rate_limiter,
            rate_limiter_per_day=daily_rate_limiter,
            rate_limit_logger=lambda message, level: self.log(message=message, level=level),
        )

        return self._trellix_client

    @property
    def timeshift(self) -> timedelta:
        """
        Get the period, before the checkpoint, read again at each run to collect late events.

        Returns:
            timedelta:
        """
        return timedelta(minutes=max(self.configuration.timeshift, 0))

    @staticmethod
    def query_start(checkpoint: datetime, timeshift: timedelta = timedelta(0)) -> datetime:
        """
        Get the date of the `GT` filter for a checkpoint: one second before the second of `checkpoint - timeshift`.

        The filter only has a second precision, and it is not known whether the API compares it with the
        milliseconds of the events. Starting one second earlier makes the whole first second readable again,
        including events at exactly `<second>.000`: the events already forwarded are skipped by `_is_new_event`.

        Args:
            checkpoint: datetime
            timeshift: timedelta

        Returns:
            datetime:
        """
        return (to_utc(checkpoint) - timeshift).replace(microsecond=0) - timedelta(seconds=1)

    def forwarded_event_keys(self) -> dict[str, datetime]:
        """
        Get the keys of the forwarded events that can be read again, with their timestamp.

        These are the events from `checkpoint - timeshift` to the checkpoint (see `_save_checkpoint`).

        Returns:
            dict[str, datetime]:
        """
        with self.context as cache:
            saved_keys: dict[str, str] = cache.get("forwarded_event_keys") or {}

        return {key: to_utc(isoparse(timestamp)) for key, timestamp in saved_keys.items()}

    async def get_trellix_epo_events(self) -> list[str]:
        """
        Collect and forward all the available trellix epo events.

        Pages are read inside one `GT <second of (checkpoint - timeshift)> - 1s` window sorted by ascending
        timestamp, following `links.next` when the API returns it and using `page[offset]` otherwise. Each page is
        pushed, then the checkpoint is saved, so a failure loses nothing and only re-reads the pages not saved yet.

        With a `timeshift`, the last minutes before the checkpoint are read again at each run: the events that the
        API returns late (with a timestamp older than the checkpoint) are forwarded, and those already forwarded
        are skipped thanks to `forwarded_event_keys`.

        Returns:
            List[str]: the ids of the forwarded events
        """
        start_date = self.last_event_date
        start_second = start_date.replace(microsecond=0)
        query_start = self.query_start(start_date, self.timeshift)
        limit = self.configuration.records_per_request

        offset = 0
        next_url: URL | None = None
        pages = 0
        # Keys of the events read during this run: skip events moved to a later page by a concurrent insertion,
        # and detect pages that bring nothing new (e.g. an API ignoring `page[offset]`)
        seen_event_keys: set[str] = set()
        result: list[str] = []

        while self.running:
            page = await self.trellix_client.get_epo_events_page(query_start, limit, offset, url=next_url)
            pages += 1

            window_start = self.last_event_date - self.timeshift
            forwarded_event_keys = self.forwarded_event_keys()

            new_events: list[TrellixResponse[EpoEventAttributes]] = []
            page_has_unseen_events = False
            for event in page.events:
                event_key = self._event_key(event)
                if event_key in seen_event_keys:
                    continue

                seen_event_keys.add(event_key)
                page_has_unseen_events = True
                if self._is_new_event(event, window_start, forwarded_event_keys):
                    new_events.append(event)

            if new_events:
                pushed_ids = await self.push_data_to_intakes(
                    [meteorjson.dumps(event.attributes.model_dump()).decode("utf-8") for event in new_events]
                )
                result.extend(pushed_ids)
                OUTCOMING_EVENTS.labels(intake_key=self.configuration.intake_key).inc(len(pushed_ids))

            # Save the checkpoint only once the events have been pushed.
            # The SDK raises when the intake rejects a chunk (after its retries), so the checkpoint is not reached then.
            self._save_checkpoint(page.events)

            logger.info(
                "Trellix ePO page {page} (offset {offset}): {count} events, {new} forwarded",
                page=pages,
                offset=offset,
                count=len(page.events),
                new=len(new_events),
            )

            if not self._has_next_page(page, limit):
                break

            # A full page made only of events already read in this run means that the pagination does not move
            # (e.g. `page[offset]` ignored): stop instead of requesting the same page until the bound.
            if not page_has_unseen_events:
                self.log(
                    message=f"Page {pages} only returned events already read in this run, stopping the pagination",
                    level="warning",
                )
                break

            # Stop at the per-run bound, but only once the checkpoint left the second the run started from:
            # the next run then starts from a new window. Otherwise, a second holding more events than one run
            # can read would be read again from its first page at every run, and the connector would be stuck.
            if pages >= MAX_PAGES_PER_RUN and self.last_event_date.replace(microsecond=0) > start_second:
                self.log(
                    message=f"Read {pages} pages in this run, the next run continues from the checkpoint",
                    level="info",
                )
                break

            offset += limit
            next_url = page.next_url

        return result

    def _is_new_event(
        self,
        event: TrellixResponse[EpoEventAttributes],
        window_start: datetime,
        forwarded_event_keys: Collection[str],
    ) -> bool:
        """
        Tell whether an event of the window was not forwarded yet.

        `window_start` is `checkpoint - timeshift`, the checkpoint being the timestamp of the newest forwarded event.
        Events older than `window_start` are not collected anymore. The others were forwarded if their key (id, or
        content digest without id) is in `forwarded_event_keys`, which holds the keys of all the forwarded events
        from `window_start`: that includes the late events forwarded after the checkpoint passed them.

        Args:
            event: TrellixResponse[EpoEventAttributes]
            window_start: datetime
            forwarded_event_keys: Collection[str]

        Returns:
            bool:
        """
        timestamp = self._event_timestamp(event)
        if timestamp is None:
            return True

        if timestamp < window_start:
            return False

        return self._event_key(event) not in forwarded_event_keys

    def _event_key(self, event: TrellixResponse[EpoEventAttributes]) -> str:
        """
        Get the key identifying an event: its id, or a digest of its content when it has none.

        This key is used for the in-run deduplication and saved in `forwarded_event_keys`, so the digest must be
        stable across fetches: it is computed on canonical JSON (sorted keys, timestamp in UTC) of the `type`
        and the attributes, which are the parsed fields of the event. Two events without id with the same
        content and timestamp are considered the same event.

        Args:
            event: TrellixResponse[EpoEventAttributes]

        Returns:
            str:
        """
        event_id = self._event_id(event)
        if event_id is not None:
            return event_id

        attributes = event.attributes.model_dump(mode="json")
        timestamp = self._event_timestamp(event)
        attributes["timestamp"] = None if timestamp is None else timestamp.isoformat()
        content = meteorjson.dumps({"type": event.type, "attributes": attributes}, option=meteorjson.OPT_SORT_KEYS)

        return "sha256:" + hashlib.sha256(content).hexdigest()

    @staticmethod
    def _has_next_page(page: EpoEventsPage, limit: int) -> bool:
        """
        Tell whether another page must be read.

        Args:
            page: EpoEventsPage
            limit: int

        Returns:
            bool:
        """
        if not page.events:
            return False

        # A JSON:API `links` object is authoritative: no `next` link means no more pages
        if page.has_links:
            return page.next_url is not None

        return len(page.events) >= limit

    @staticmethod
    def _event_id(event: TrellixResponse[EpoEventAttributes]) -> str | None:
        return event.id or event.attributes.autoguid

    @staticmethod
    def _event_timestamp(event: TrellixResponse[EpoEventAttributes]) -> datetime | None:
        timestamp = event.attributes.timestamp
        return None if timestamp is None else to_utc(timestamp)

    def _save_checkpoint(self, events: list[TrellixResponse[EpoEventAttributes]]) -> None:
        """
        Save the timestamp (UTC) of the newest event and the keys of the events that can be read again.

        The key is the event id, or a digest of the event content when it has no id (see `_event_key`).

        The checkpoint never moves backward. The keys of the events from `checkpoint - timeshift` (the start of the
        window read again by the next run) are merged with those already saved, and the older ones are dropped.
        They are never truncated otherwise: dropping some would forward their events again. Their number is
        bounded by the number of events in the `timeshift` period, plus those sharing the checkpoint timestamp.

        Args:
            events: list[TrellixResponse[EpoEventAttributes]]
        """
        timestamps = [timestamp for event in events if (timestamp := self._event_timestamp(event)) is not None]
        if not timestamps:
            return

        checkpoint_date = max(self.last_event_date, max(timestamps))
        window_start = checkpoint_date - self.timeshift

        forwarded_event_keys = {
            key: timestamp for key, timestamp in self.forwarded_event_keys().items() if timestamp >= window_start
        }
        for event in events:
            timestamp = self._event_timestamp(event)
            if timestamp is not None and timestamp >= window_start:
                forwarded_event_keys.setdefault(self._event_key(event), timestamp)

        with self.context as cache:
            cache["last_event_date"] = checkpoint_date.isoformat()
            cache["forwarded_event_keys"] = {
                key: timestamp.isoformat() for key, timestamp in forwarded_event_keys.items()
            }

    async def async_run(self) -> None:  # pragma: no cover
        previous_processing_end: float | None = None

        while self.running:
            try:
                processing_start = time.time()
                if previous_processing_end is not None:
                    EVENTS_LAG.labels(intake_key=self.configuration.intake_key).set(
                        processing_start - previous_processing_end
                    )

                message_ids: list[str] = await self.get_trellix_epo_events()
                processing_end = time.time()

                log_message = "No records to forward"
                if len(message_ids) > 0:
                    log_message = f"Pushed {len(message_ids)} records"

                self.log(message=log_message, level="info")

                processing_time = processing_end - processing_start
                logger.info(
                    "Processing took {processing_time} seconds",
                    processing_time=processing_time,
                )

                FORWARD_EVENTS_DURATION.labels(intake_key=self.configuration.intake_key).observe(processing_time)

                # compute the remaining sleeping time. If greater than 0 and no messages where fetched, pause the connector
                delta_sleep = self.configuration.frequency - processing_time
                if len(message_ids) == 0 and delta_sleep > 0:
                    self.log(message=f"Next batch in the future. Waiting {delta_sleep} seconds", level="info")
                    await asyncio.sleep(delta_sleep)

            except Exception as e:
                self.log_exception(e, message="Error while running Trellix EPO")
                await asyncio.sleep(self.configuration.frequency)

    def run(self) -> None:
        """Runs TrellixEdr."""
        asyncio.run(self.async_run())
