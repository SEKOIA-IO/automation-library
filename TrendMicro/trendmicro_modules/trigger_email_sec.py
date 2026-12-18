import time
import traceback
import urllib.parse
from collections.abc import Generator
from functools import cached_property
from threading import Event, Lock, Thread
from typing import Any

import meteorjson
from pydantic import Field
from sekoia_automation.connector import Connector, DefaultConnectorConfiguration
from sekoia_automation.storage import PersistentJSON

from . import TrendMicroModule
from .client import ApiClient
from .helpers import iso8601_to_timestamp, unixtime_to_iso8601
from .metrics import EVENTS_LAG, FORWARD_EVENTS_DURATION, INCOMING_MESSAGES, OUTCOMING_EVENTS


class LogsPageRequestError(Exception):
    pass


class TrendMicroConnectorConfiguration(DefaultConnectorConfiguration):
    service_url: str = Field(..., description="Service URL")
    username: str = Field(..., description="Username")
    api_key: str = Field(..., description="API key", json_schema_extra={"secret": True})
    frequency: int = 60
    batch_size: int = 500


class TrendMicroWorker(Thread):
    API_VERSION = "v1"

    # Maximum duration of the window collected by one run. Each run completes its window and saves the checkpoint,
    # so a backlog is drained over several runs and the memory used by a run is bounded by the events of a window.
    MAX_WINDOW_DURATION = 60 * 60  # in seconds

    # Logs can be indexed by the API some time after their genTime. A window ends this delay before now, and the
    # checkpoint moves to the end of the window once it is complete: a log indexed within this delay is collected,
    # whatever the genTime of the other logs, and a quiet tenant polls a constant window.
    LATE_EVENTS_DELAY = 5 * 60  # in seconds

    def __init__(self, connector: TrendMicroEmailSecurityConnector, log_type: str):
        super().__init__()

        self.log_type = log_type
        self.connector = connector

        self.service_url = connector.configuration.service_url.rstrip("/")
        if self.service_url.startswith("http://"):
            self.service_url = f"https://{self.service_url[7:]}"

        elif not self.service_url.startswith("https://"):
            self.service_url = f"https://{self.service_url}"

        self._stop_event = Event()
        self.all_pages_fetched = False

        # genTime and metadata of the events already pushed from a window whose pages could not all be fetched.
        # The checkpoint isn't saved for such a window, so it is collected again on the next run: these events are
        # kept in memory until the window is complete so that each retry doesn't push them again.
        self.incomplete_window_events: list[tuple[int | None, dict[str, Any]]] = []

    def stop(self):
        self._stop_event.set()

    @property
    def running(self):
        return not self._stop_event.is_set()

    @property
    def frequency(self):
        return self.connector.configuration.frequency

    @cached_property
    def client(self) -> ApiClient:
        return ApiClient(username=self.connector.configuration.username, api_key=self.connector.configuration.api_key)

    def get_last_timestamp(self) -> int:
        now = int(time.time())  # in seconds

        with self.connector.context_lock, self.connector.context as cache:
            most_recent_ts_seen = cache.get(self.log_type, {}).get("last_timestamp")

        # if undefined, retrieve the events of the 5 minutes before the delay for late events.
        # This lower bound is persisted: if the first window is interrupted, the next run must restart from it
        # instead of computing a later one, otherwise the events of the unread pages would be skipped.
        if most_recent_ts_seen is None:
            most_recent_ts_seen = now - self.LATE_EVENTS_DELAY - 5 * 60
            self.set_last_timestamp(most_recent_ts_seen)
            return most_recent_ts_seen

        # We can't retrieve messages older than 72 hours
        one_week_ago = now - 72 * 60 * 60
        if most_recent_ts_seen < one_week_ago:
            most_recent_ts_seen = one_week_ago

        return most_recent_ts_seen

    def get_recent_pushed_events(self) -> list[Any]:
        with self.connector.context_lock, self.connector.context as cache:
            result = cache.get(self.log_type, {}).get("recent_pushed_events", [])

        return result

    def set_last_timestamp(self, last_timestamp: int) -> None:
        with self.connector.context_lock, self.connector.context as cache:
            cache.setdefault(self.log_type, {})["last_timestamp"] = last_timestamp

    # Several logs can share the same mail and action (e.g. one per recipient, or successive deferrals):
    # the recipient and the generation time are part of the identity of a log
    EVENT_KEY_FIELDS = ("mailID", "messageID", "action", "recipient", "genTime")

    @classmethod
    def get_event_metadata(cls, event: dict[str, Any]) -> dict[str, Any]:
        return {field: event.get(field) for field in cls.EVENT_KEY_FIELDS}

    @classmethod
    def get_event_key(cls, metadata: dict[str, Any]) -> tuple:
        return tuple(
            tuple(value) if isinstance(value, list) else value for value in map(metadata.get, cls.EVENT_KEY_FIELDS)
        )

    def set_recent_pushed_events(self, events: list[Any]) -> None:
        with self.connector.context_lock, self.connector.context as cache:
            cache.setdefault(self.log_type, {})["recent_pushed_events"] = [
                self.get_event_metadata(event) for event in events
            ]

    @staticmethod
    def get_event_timestamp(event: dict[str, Any]) -> int | None:
        try:
            return iso8601_to_timestamp(event["genTime"])

        except KeyError, TypeError, ValueError:
            return None

    def log(self, *args, **kwargs):
        self.connector.log(*args, **kwargs)

    def log_exception(self, *args, **kwargs):
        self.connector.log_exception(*args, **kwargs)

    def request_logs_page(self, params: dict) -> dict | None:
        url = f"{self.service_url}/api/{self.API_VERSION}/log/mailtrackinglog"
        response = self.client.get(url, params=params, timeout=60)

        if not response.ok:
            self.log(
                message=(
                    f"Request on Trend Micro Email Security API to fetch {response.url} "
                    f"failed with status {response.status_code} - {response.reason}: {response.text}"
                ),
                level="error",
            )

            raise LogsPageRequestError(f"Failed to fetch {response.url} (status {response.status_code})")

        else:
            content = response.json() if len(response.content) > 0 else None
            return content

    def iterate_through_pages(self, from_timestamp: int, to_timestamp: int) -> Generator[list]:
        params = {
            "type": self.log_type,
            "start": unixtime_to_iso8601(from_timestamp),
            "end": unixtime_to_iso8601(to_timestamp),
            "limit": self.connector.configuration.batch_size,
        }
        self.all_pages_fetched = False

        while self.running:
            try:
                content = self.request_logs_page(params=params)

            except LogsPageRequestError:
                # the window is incomplete and will be retried on the next run, after the batch delay
                if "token" in params:
                    self.log(
                        message=f"{self.log_type}: Failed to fetch the next page of events. The window will be retried",  # noqa: E501
                        level="warning",
                    )
                return

            if content is None:
                # only a response without nextToken ends the window: an empty body behind a nextToken may hide
                # unread pages, so the window is considered incomplete and will be retried
                if "token" in params:
                    self.log(
                        message=f"{self.log_type}: Empty response for the next page of events. The window will be retried",  # noqa: E501
                        level="warning",
                    )
                    return

                self.all_pages_fetched = True
                return

            events = content.get("logs")
            next_token = content.get("nextToken")

            # an empty page can still be followed by other pages: only the absence of nextToken ends the window
            if events:
                yield events

            if next_token is not None:
                params["token"] = urllib.parse.unquote(next_token)  # it's provided url-encoded by API

            else:
                self.all_pages_fetched = True
                return

    def fetch_events(self, from_timestamp: int, to_timestamp: int) -> Generator[list]:
        for events in self.iterate_through_pages(from_timestamp, to_timestamp):
            if events:
                yield events

    def next_batch(self):
        batch_start_time = time.time()

        previous_timestamp = self.get_last_timestamp()
        # the window ends LATE_EVENTS_DELAY before now, so that logs indexed late are collected, and is bounded:
        # a backlog is collected over several runs, each one saving its checkpoint
        collection_limit = int(time.time()) - self.LATE_EVENTS_DELAY
        window_end = min(collection_limit, previous_timestamp + self.MAX_WINDOW_DURATION)
        is_catching_up = window_end < collection_limit

        if window_end <= previous_timestamp:
            # the checkpoint is already at the collection limit: wait for the next batch
            self.log(message=f"{self.log_type}: No events to forward", level="info")
            time.sleep(self.frequency)
            return

        # Events cached by previous versions lack recipient and genTime: they never match, so the few events of
        # the boundary second are pushed again once after an upgrade, rather than dropping distinct logs that share
        # the same mail and action
        recent_pushed_events = {self.get_event_key(metadata) for metadata in self.get_recent_pushed_events()}

        # keep only the genTime and the metadata of the pushed events, not their payloads,
        # to bound the memory used by a large catch-up window.
        # Start from the events already pushed by the previous, incomplete, attempts of this window. The list is
        # the worker's own and is extended in place after each successful push: if this attempt is interrupted by
        # an exception (request timeout, intake failure...), the retry still knows what was already forwarded.
        # It is cleared only once the complete window is committed.
        pushed_events: list[tuple[int | None, dict[str, Any]]] = self.incomplete_window_events
        recent_pushed_events.update(self.get_event_key(metadata) for _, metadata in pushed_events)

        # Iterate through all the pages of the window and push each page as soon as it is fetched
        for events in self.fetch_events(previous_timestamp, window_end):
            # skip the events already pushed in the previous run (boundary second) or earlier in this run
            next_events = []
            for event in events:
                event_key = self.get_event_key(event)
                if event_key not in recent_pushed_events:
                    recent_pushed_events.add(event_key)
                    next_events.append(event)

            if len(next_events) > 0:
                # computed before the push: a failure here must not leave pushed events unremembered
                next_pushed_events = [
                    (self.get_event_timestamp(event), self.get_event_metadata(event)) for event in next_events
                ]
                batch_of_events = [meteorjson.dumps(event).decode("utf-8") for event in next_events]
                self.log(
                    message=f"{self.log_type}: Forwarded {len(next_events)} events to the intake",
                    level="info",
                )
                INCOMING_MESSAGES.labels(intake_key=self.connector.configuration.intake_key, type=self.log_type).inc(
                    len(next_events)
                )

                self.connector.push_events_to_intakes(events=batch_of_events)
                pushed_events.extend(next_pushed_events)

                OUTCOMING_EVENTS.labels(intake_key=self.connector.configuration.intake_key, type=self.log_type).inc(
                    len(batch_of_events)
                )

            if not self.running:
                break

        # The API doesn't guarantee that logs are sorted by genTime, so the maximum genTime of a page can be newer
        # than events of the pages not fetched yet. The checkpoint is therefore persisted only once all the pages
        # of the window have been pushed: an interruption between pages leads to the window being collected again
        # (duplicates are possible) instead of skipping unpushed events.
        if self.all_pages_fetched:
            # The window is complete: the checkpoint moves to its end. It doesn't depend on the genTime of the
            # returned logs, so a log generated before the end of the window but indexed late, within
            # LATE_EVENTS_DELAY, is still in the next window.
            self.set_last_timestamp(window_end)
            # The next run queries from the checkpoint second, inclusive: only the events of this second (or later,
            # if the API returned any) have to be remembered to avoid duplicates, which keeps the cache bounded.
            # The events remembered by previous runs are kept as long as they are not behind the new checkpoint.
            self.set_recent_pushed_events(
                [
                    metadata
                    for metadata in self.get_recent_pushed_events()
                    if (gen_time := self.get_event_timestamp(metadata)) is not None and gen_time >= window_end
                ]
                + [metadata for gen_time, metadata in pushed_events if gen_time is not None and gen_time >= window_end]
            )
            # the window is committed: its events no longer need to be remembered
            self.incomplete_window_events = []

            gen_times = [gen_time for gen_time, _ in pushed_events if gen_time is not None]
            if len(gen_times) > 0:
                events_lag = int(time.time()) - max(gen_times)
                EVENTS_LAG.labels(intake_key=self.connector.configuration.intake_key, type=self.log_type).set(
                    events_lag
                )

            if len(pushed_events) == 0:
                self.log(message=f"{self.log_type}: No events to forward", level="info")

        else:
            # the window will be collected again: self.incomplete_window_events keeps what was already pushed
            # a failed window is retried after the batch delay
            is_catching_up = False

        # get the ending time and compute the duration to fetch the events
        batch_end_time = time.time()
        batch_duration = int(batch_end_time - batch_start_time)

        FORWARD_EVENTS_DURATION.labels(intake_key=self.connector.configuration.intake_key, type=self.log_type).observe(
            batch_duration
        )

        # the backlog is collected without waiting between windows
        if is_catching_up:
            return

        # compute the remaining sleeping time. If greater than 0, sleep
        delta_sleep = self.frequency - batch_duration
        if delta_sleep > 0:
            self.log(
                message=f"{self.log_type}: Next batch in the future. Waiting {delta_sleep} seconds",
                level="info",
            )
            time.sleep(delta_sleep)

    def run(self):  # pragma: no cover
        self.log(
            message=f"Start fetching `{self.log_type}` logs from Trend Micro Email Security",
            level="info",
        )

        while self.running:
            try:
                self.next_batch()

            except Exception as error:
                traceback.print_exc()
                self.log_exception(error, message="Failed to forward events")


class TrendMicroEmailSecurityConnector(Connector):
    configuration: TrendMicroConnectorConfiguration
    module: TrendMicroModule

    WORKER_TYPES = ("accepted_traffic", "blocked_traffic")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.context = PersistentJSON("context.json", self._data_path)
        self.context_lock = Lock()

        self.consumers = {}

    def start_consumers(self) -> dict[str, TrendMicroWorker]:
        consumers = {}

        for consumer_name in self.WORKER_TYPES:
            self.log(message=f"Start `{consumer_name}` consumer", level="info")
            consumers[consumer_name] = TrendMicroWorker(connector=self, log_type=consumer_name)
            consumers[consumer_name].start()

        return consumers

    def supervise_consumers(self, consumers: dict[str, TrendMicroWorker]):
        for consumer_name, consumer in consumers.items():
            if consumer is None or (not consumer.is_alive() and consumer.running):
                self.log(message=f"Restarting `{consumer_name}` consumer", level="info")

                consumers[consumer_name] = TrendMicroWorker(connector=self, log_type=consumer_name)
                consumers[consumer_name].start()

    def stop_consumers(self, consumers: dict[str, TrendMicroWorker]):
        for consumer_name, consumer in consumers.items():
            if consumer is not None and consumer.is_alive():
                self.log(message=f"Stopping `{consumer_name}` consumer", level="info")
                consumer.stop()

    def run(self):  # pragma: no cover
        consumers = self.start_consumers()

        while self.running:
            self.supervise_consumers(consumers)
            time.sleep(5)

        self.stop_consumers(consumers)
