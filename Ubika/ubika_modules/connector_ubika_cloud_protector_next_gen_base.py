import json
import time
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from functools import cached_property
from typing import Any
from urllib.parse import urljoin

import httpx
import meteorjson
from cachetools import Cache, LRUCache
from dateutil.parser import isoparse
from pydantic import Field
from sekoia_automation.connector import Connector, DefaultConnectorConfiguration
from sekoia_automation.constants import EVENT_BYTES_MAX_SIZE
from sekoia_automation.storage import PersistentJSON
from tenacity import Retrying, stop_after_delay, stop_when_event_set

from . import UbikaModule
from .client import UbikaCloudProtectorNextGenApiClient
from .client.auth import AuthorizationError, AuthorizationTimeoutError, InvalidRefreshTokenError
from .metrics import EVENTS_LAG, FORWARD_EVENTS_DURATION, INCOMING_MESSAGES, OUTCOMING_EVENTS
from .timestepper import TimeStepper

# Ceiling, in seconds, of the exponential delay before retrying a failed time window
BACKOFF_MAX_DELAY = 60

# Number of incomplete pushes in a row after which the collection is reported as blocked
INCOMPLETE_PUSHES_BEFORE_ALERT = 5

# Seconds during which the SDK retries a push (one hour by default). Short, as the time window is retried anyway:
# the failure is reported and the lag updated sooner
PUSH_RETRY_MAX_DELAY = 300


class FetchEventsException(Exception):
    """Raised on non-2xx responses from the Ubika API."""


class IncompletePushError(Exception):
    """Raised when the intake did not acknowledge every event of a page."""


class UbikaCloudProtectorNextGenBaseConnectorConfiguration(DefaultConnectorConfiguration):
    """
    Common configuration for all NextGen connectors.
    """

    namespace: str = Field(..., description="Namespace")
    refresh_token: str = Field(..., description="Refresh API token", json_schema_extra={"secret": True})

    base_url: str = Field("https://api.ubika.io/", description="API base URL")
    frequency: int = Field(60, description="Batch frequency in seconds", ge=1)
    chunk_size: int = Field(1000, description="The size of chunks for the batch processing", ge=1)
    timedelta: int = Field(
        5,
        description="The temporal shift, in the past, in minutes, the connector applies when fetching the events",
        ge=1,
    )
    start_time: int = Field(1, description="The number of hours from which events should be queried", ge=0)


class UbikaCloudProtectorNextGenBaseConnector(Connector):
    """
    Base class for Next-Gen connectors. Provides:

      • `self.client` (@cached_property) for HTTP+auth
      • `_handle_response_error()`
      • `_get_pages(endpoint, params)` for cursor+token pagination
      • `self.context` (PersistentJSON) to store a checkpoint
      • common config in UbikaCloudProtectorNextGenBaseConnectorConfiguration
      • Generic `next_batch()` and `filter_processed_events()` for subclasses
    """

    module: UbikaModule

    NAME: str = "Ubika Cloud Protector NextGen Base"
    configuration: UbikaCloudProtectorNextGenBaseConnectorConfiguration

    cache_size: int = 1000  # Default cache size, can be overridden in subclasses
    endpoint: str = ""  # Must be set by subclasses (e.g., "security-events", "traffic-logs")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Single file to store our checkpoint
        self.context = PersistentJSON("context.json", self.data_path)
        # Cache context for storing event hashes
        self.cache_context = PersistentJSON("cache.json", self.data_path)
        self.events_cache: Cache = self.load_events_cache()
        # HTTP client for API requests (lazily initialized)
        self._client: UbikaCloudProtectorNextGenApiClient | None = None
        # Kept on the instance: run() returns after a failure, and the SDK calls it again
        self._consecutive_failures = 0
        self._consecutive_incomplete_pushes = 0
        # Ids of the current time window that the intake acknowledged: unlike the events cache, it has no size limit,
        # so that a retried window does not send them again
        self._window_event_ids: set[str] = set()
        self._window: tuple[datetime, datetime] | None = None
        # Whether the connector was stopped before it fetched all the pages of the current window
        self._pagination_interrupted = False

    def _retry(self) -> Retrying:
        """
        Retry policy of the pushes to the intake: the one of the SDK, for a shorter time.
        It gives up when the connector is stopped, as the time window is retried at the next start.
        """
        return (
            super()._retry().copy(stop=stop_after_delay(PUSH_RETRY_MAX_DELAY) | stop_when_event_set(self._stop_event))
        )

    def load_events_cache(self) -> Cache:
        """
        Load the events cache.
        """
        cache: Cache = LRUCache(maxsize=self.cache_size)

        with self.cache_context as context:
            # load the cache from the context
            events_cache = context.get("events_cache", [])

        for event_hash in events_cache:
            cache[event_hash] = True

        return cache

    def save_events_cache(self) -> None:
        """
        Save the events cache.
        """
        with self.cache_context as context:
            # save the events cache to the context
            context["events_cache"] = list(self.events_cache.keys())

    @property
    def client(self) -> UbikaCloudProtectorNextGenApiClient:
        """
        HTTP client that automatically injects tokens and handles rate‐limits.
        Lazily initialized on first access; use _client to manage lifecycle.
        """
        if self._client is None:
            self._client = UbikaCloudProtectorNextGenApiClient(refresh_token=self.configuration.refresh_token)
        return self._client

    @cached_property
    def stepper(self) -> TimeStepper:
        """
        Create a TimeStepper instance to manage time ranges for event collection.
        Reads the most recent date from context, or creates a new one if not found.
        """
        with self.context as cache:
            most_recent_date_str = cache.get("most_recent_date_seen")

            # If not defined, create a new time stepper from the configuration
            if most_recent_date_str is None:
                return TimeStepper.create(
                    self,
                    self.configuration.frequency,
                    self.configuration.timedelta,
                    self.configuration.start_time,
                )

            # Parse the most recent requested date
            most_recent_date = isoparse(most_recent_date_str)

            # Ensure we do not go back more than one week
            now = datetime.now(UTC)
            one_week_ago = now - timedelta(days=7)
            # If the most recent date is older than one week, set it to one week ago
            if most_recent_date < one_week_ago:
                most_recent_date = one_week_ago

            # Create a time stepper from the most recent date seen
            return TimeStepper.create_from_time(
                self,
                most_recent_date,
                self.configuration.frequency,
                self.configuration.timedelta,
            )

    def _handle_response_error(self, response: httpx.Response) -> None:
        if not response.is_success:
            try:
                error_data = response.json()
                message = (
                    f"Request on {self.NAME} API to fetch events failed with status "
                    f"{response.status_code} - {error_data} on {response.request.url}"
                )
            except (ValueError, KeyError):
                message = (
                    f"Request on {self.NAME} API to fetch events failed with status "
                    f"{response.status_code} - {response.text} on {response.request.url}"
                )
            raise FetchEventsException(message)

    def _get_pages(self, endpoint: str, params: dict[str, Any]) -> Generator[list[dict], None, None]:
        """
        Generic paginator against the Ubika NextGen API.

        Args:
            endpoint: path under /v1/ns/{namespace}/…  (e.g. "security-events" or "traffic-logs")
            params: filters, e.g. {"filters.fromDate": 12345}

        Yields:
            one page = list of dicts under spec.items
        """
        # Build URL using the configured namespace
        # Guarantee the overall prefix ends in a slash so join() can drop extra slashes but never smash paths
        prefix = self.configuration.base_url.rstrip("/") + "/"
        path = f"rest/logs.ubika.io/v1/ns/{self.configuration.namespace}/{endpoint}"
        url = urljoin(prefix, path)
        headers = {"Content-Type": "application/json"}

        # First request using UbikaCloudProtectorNextGenApiClient
        response = self._safe_get_page(url=url, params=params, headers=headers, initial=True)

        # Loop until the connector is asked to stop
        while not self._stop_event.is_set():
            # Centralized HTTP error handling
            self._handle_response_error(response)

            # Parse the HTTP response body into a Python dict
            payload = response.json()

            # Extract events from the 'spec.items' field
            items = payload.get("spec", {}).get("items", [])
            if not items:
                # Stop when the list of events is empty
                self.log(message="The last page of events was empty.", level="info")
                return

            # Yield the current batch of items
            INCOMING_MESSAGES.labels(intake_key=self.configuration.intake_key).inc(len(items))
            yield items

            # Look for a nextPageToken to fetch further pages
            # A nextPageToken is an opaque cursor used to fetch the next page of results
            # An opaque cursor is a pagination token whose internal contents are hidden
            # and must be passed back verbatim
            token = payload.get("spec", {}).get("nextPageToken")
            if not token:
                # No more pages, end generator
                return

            # Fetch the next page using the pageToken
            response = self._safe_get_page(
                url=url,
                params={
                    "pagination.pageToken": token,
                    "pagination.pageSize": self.configuration.chunk_size,
                    "pagination.realtime": True,
                },
                headers=headers,
                initial=False,
            )

        self._pagination_interrupted = True

    def _safe_get_page(self, url: str, *, params, headers, initial: bool) -> httpx.Response:
        """
        Wrap client.get and centralize the AuthorizationError / Timeout logging.
        initial=True means "on initial fetch", otherwise "on next page".
        """
        phase = "initial fetch" if initial else "next page"
        try:
            return self.client.get(url, params=params, headers=headers, timeout=60)

        except InvalidRefreshTokenError as err:
            # A critical log stops the connector until a user restarts it: only for a configuration problem
            msg = err.args[1] if len(err.args) > 1 else str(err)
            self.log(f"Invalid refresh token on {phase}, check the configuration: {msg}", level="critical")
            raise

        except AuthorizationError as err:
            # Handle the other authorization failures, e.g. an outage: the connector will retry
            msg = err.args[1] if len(err.args) > 1 else str(err)
            self.log(f"Authorization error on {phase}: {msg}", level="error")
            raise

        except AuthorizationTimeoutError as err:
            # Handle token-refresh timeouts
            msg = err.args[1] if len(err.args) > 1 else str(err)
            self.log(f"Authorization timeout on {phase}: {msg}", level="error")
            raise

    def get_event_id(self, event: dict) -> str | None:
        """
        Extract the unique event ID from an event dict.
        Must be implemented by subclasses.

        Args:
            event: event dictionary

        Returns:
            unique event identifier, or None if not available
        """
        raise NotImplementedError("Subclasses must implement get_event_id()")

    @staticmethod
    def get_event_timestamp(event: dict) -> int | None:
        """
        Extract the event timestamp, in milliseconds, from an event dict.

        Returns:
            the timestamp, or None if it is missing or malformed
        """
        try:
            return int(event["timestamp"])
        except (KeyError, TypeError, ValueError, OverflowError):
            return None

    def split_events_at_window_end(self, events: list[dict], end_timestamp: int) -> tuple[list[dict], bool]:
        """
        Keep the events of the time window and detect when a page goes beyond it.

        Only the first request of a batch carries `filters.toDate`: the next pages are
        requested with the page token alone, so the API returns them past the end of the window.

        Args:
            events: one page of events
            end_timestamp: end of the time window, in milliseconds

        Returns:
            the events up to the end of the window (events without a valid timestamp are kept),
            and whether the page contained events after the end of the window
        """
        events_in_window = []
        events_without_timestamp = 0
        for event in events:
            timestamp = self.get_event_timestamp(event)
            if timestamp is None:
                events_without_timestamp += 1
                events_in_window.append(event)
            elif timestamp <= end_timestamp:
                events_in_window.append(event)

        # Without timestamps, the end of the window cannot be detected and the batch paginates up to now
        if events_without_timestamp > 0:
            self.log(
                message=f"{events_without_timestamp} events without a valid timestamp: "
                "they cannot be checked against the end of the time window",
                level="warning",
            )

        return events_in_window, len(events_in_window) < len(events)

    def filter_processed_events(self, events: list[dict]) -> list[dict]:
        """
        Filter out events that have already been processed using the events cache, and the duplicates in the list.

        The cache is not updated: call `mark_events_as_processed` once the intake acknowledged the events.

        Args:
            events: list of event dictionaries

        Returns:
            filtered list containing only new events
        """
        filtered_events = []
        seen_ids: set[str] = set()

        for event in events:
            event_id = self.get_event_id(event)

            # Corrupted or partial events without identifier are still forwarded,
            # but cannot be deduplicated.
            if event_id is None:
                filtered_events.append(event)
                continue

            # Keep the event if its id was neither processed nor already seen in this list
            if (
                event_id not in self.events_cache
                and event_id not in self._window_event_ids
                and event_id not in seen_ids
            ):
                filtered_events.append(event)
                seen_ids.add(event_id)

        return filtered_events

    def mark_events_as_processed(self, events: list[dict]) -> None:
        """
        Add the ids of the events to the events cache and to the ids of the current window.

        Args:
            events: list of event dictionaries
        """
        for event in events:
            event_id = self.get_event_id(event)
            if event_id is not None:
                self.events_cache[event_id] = True
                self._window_event_ids.add(event_id)

    @staticmethod
    def serialize_event(event: dict) -> str:
        """
        Serialize an event.

        meteorjson refuses some values that `response.json()` accepts, such as lone surrogates or huge integers,
        which attack payloads may contain. The standard library supports them.
        """
        try:
            return meteorjson.dumps(event).decode("utf-8")
        except (TypeError, ValueError):
            serialized_event = json.dumps(event, separators=(",", ":"), ensure_ascii=False)
            # Escape the lone surrogates only (`\\ud800`): escaping every non-ASCII character could make
            # the event exceed the size limit of the intake
            return serialized_event.encode("utf-8", "backslashreplace").decode("utf-8")

    def serialize_events(self, events: list[dict]) -> list[str]:
        """
        Serialize the events, without the ones that are too long for the intake.

        The intake refuses them every time, so their time window would be retried forever. Its limit is in bytes,
        whereas the SDK counts characters in `Connector._chunk_events`: an event with multi-byte characters
        may pass the check of the SDK and still be refused.

        Args:
            events: list of event dictionaries

        Returns:
            the serialized events to push
        """
        events_to_push = []
        discarded_events = []
        for event in events:
            serialized_event = self.serialize_event(event)
            if len(serialized_event.encode("utf-8")) > EVENT_BYTES_MAX_SIZE:
                discarded_events.append(event)
            else:
                events_to_push.append(serialized_event)

        if discarded_events:
            # Right now: a retry of the window must not report them again
            self.mark_events_as_processed(discarded_events)
            self.put_discarded_events(intake_key=self.configuration.intake_key, count=len(discarded_events))
            self.log(
                message=f"Discarded {len(discarded_events)} events longer than {EVENT_BYTES_MAX_SIZE} bytes",
                level="warning",
            )

        return events_to_push

    def forward_page(self, events: list[str]) -> None:
        """
        Push the events of a page to the intake and check that all of them were acknowledged.

        The SDK logs the push failures without raising, and does not tell which events were refused. The time window
        is retried from this page, so the events of the page that were accepted are duplicated at each retry
        rather than lost.

        Args:
            events: serialized events

        Raises:
            IncompletePushError: the intake did not acknowledge every event
        """
        acknowledged = len(self.push_events_to_intakes(events=events))
        OUTCOMING_EVENTS.labels(intake_key=self.configuration.intake_key).inc(acknowledged)

        if acknowledged < len(events):
            raise IncompletePushError(
                f"The intake acknowledged {acknowledged} of {len(events)} events: the time window will be retried"
            )

    def _save_starting_point(self, start: datetime) -> None:
        """
        Save the start of the first window as the checkpoint, if there is none yet: otherwise, a restart
        before the end of this window would compute a later starting point and skip events.

        Args:
            start: start time of the window
        """
        with self.context as cache:
            cache.setdefault("most_recent_date_seen", start.isoformat())

    def next_batch(self, start: datetime, end: datetime) -> None:
        """
        Fetch pages for the given time range, serialize and push events to intake.
        Updates the checkpoint with the end time, unless the intake did not acknowledge every event
        or the connector is stopped before the last page.

        Args:
            start: start time of the batch window
            end: end time of the batch window

        Raises:
            IncompletePushError: the intake did not acknowledge every event of a page
        """
        # Save the starting time
        batch_start_time = time.time()
        start_timestamp = int(start.timestamp() * 1000)
        end_timestamp = int(end.timestamp() * 1000)

        self._pagination_interrupted = False

        # Forget the ids when the window changes, rather than when it completes: a log that raises in between
        # makes the connector fetch the same window again
        if self._window != (start, end):
            self._window = (start, end)
            self._window_event_ids.clear()

        # Fetch all pages for this time range
        for events in self._get_pages(
            endpoint=self.endpoint,
            params={
                "filters.fromDate": start_timestamp,
                "filters.toDate": end_timestamp,
                "pagination.pageSize": self.configuration.chunk_size,
                "pagination.realtime": True,
            },
        ):
            # Not before the API answers, so that the user can still fix `start_time` with the token
            self._save_starting_point(start)

            # Drop the events after the window before deduplication: they must not enter the cache,
            # the next windows will collect them
            events_in_window, reached_window_end = self.split_events_at_window_end(events, end_timestamp)

            filtered_events = self.filter_processed_events(events_in_window)
            batch_of_events = self.serialize_events(filtered_events)

            # If the batch is not empty, push it
            if len(batch_of_events) > 0:
                self.forward_page(batch_of_events)

            # Only now that the page is forwarded: the events of a failed push must not be filtered out on retry.
            # Before any log, which may raise: the accepted events would be sent again
            self.mark_events_as_processed(filtered_events)

            if len(batch_of_events) > 0:
                self.log(message=f"Forwarded {len(batch_of_events)} events to the intake", level="info")
            else:
                self.log(message="No events to forward", level="info")

            # With `pagination.realtime=true`, the API returns the events from oldest to newest (UBIKA REST API
            # reference), so the next pages are all after the end of the window. In this mode, the page token
            # pulls the events continuously, regardless of `filters.toDate`.
            if reached_window_end:
                self.log(message="Reached the end of the time window", level="debug")
                break

        # Just in case
        self.save_events_cache()

        # Pages are missing: keep the checkpoint, the window will be fetched again at the next start
        if self._pagination_interrupted:
            # The connector may have been stopped during the first request, before any page
            self._save_starting_point(start)
            self.log(message="Connector stopping: the time window will be fetched again", level="info")
            return

        # Update checkpoint with the end time of this batch
        with self.context as cache:
            cache["most_recent_date_seen"] = end.isoformat()

        # Get the ending time and compute the duration to fetch the events
        batch_end_time = time.time()
        batch_duration = int(batch_end_time - batch_start_time)
        self.log(
            message=f"Fetched and forwarded events in {batch_duration} seconds",
            level="debug",
        )
        FORWARD_EVENTS_DURATION.labels(intake_key=self.configuration.intake_key).observe(batch_duration)

    def _report_failure(self, error: Exception, end: datetime) -> None:
        """
        Log a failed time window and update the lag, which the stepper only computes after a successful window.

        Args:
            error: the error raised by `next_batch`
            end: end time of the failed window
        """
        lag = datetime.now(UTC) - timedelta(minutes=self.configuration.timedelta) - end
        EVENTS_LAG.labels(intake_key=self.configuration.intake_key).set(int(lag.total_seconds()))

        if not isinstance(error, IncompletePushError):
            self.log_exception(error, message="Failed to fetch events")
            return

        self.log_exception(error, message="Failed to forward events to the intake")
        self._consecutive_incomplete_pushes += 1
        if self._consecutive_incomplete_pushes == INCOMPLETE_PUSHES_BEFORE_ALERT:
            # Not `critical`: it would stop the connector, for a failure that is not due to its configuration
            self.log(
                message=f"The intake keeps refusing events of the time window ending at {end.isoformat()} "
                f"({self._consecutive_incomplete_pushes} attempts in a row): the collection is blocked "
                "until the intake accepts them",
                level="error",
            )

    def _backoff(self) -> None:
        """
        Wait before retrying a failed window: 2, 4, 8... seconds, up to `BACKOFF_MAX_DELAY`.
        Returns early when the connector is stopped.
        """
        self._consecutive_failures += 1
        # Bound the exponent as well, it would otherwise grow during the whole outage
        delay = min(BACKOFF_MAX_DELAY, 2 ** min(self._consecutive_failures, 10))
        self.log(message=f"Retrying the time window in {delay} seconds", level="info")
        self._stop_event.wait(delay)

    def run(self) -> None:
        """
        Main loop using TimeStepper to manage time ranges:
        1) Use stepper.ranges() to get successive time windows
        2) For each window, call next_batch() to fetch and push events
        3) Stepper manages sleep timing and lag handling
        4) When a window fails, wait then return: the SDK calls run() again, which retries the same window
        """
        failed = False
        self.log(message=f"Start fetching {self.NAME} events", level="info")

        try:
            for start, end in self.stepper.ranges():
                # Check if we need to stop
                if self._stop_event.is_set():
                    break

                try:
                    self.next_batch(start, end)
                except Exception as error:
                    failed = True
                    self._report_failure(error, end)
                    break

                self._consecutive_failures = 0
                self._consecutive_incomplete_pushes = 0

        finally:
            # Cleanup on stop or fatal error
            if self._client is not None:
                # Use _client directly to close only an already-instantiated client,
                # avoiding lazy creation of a fresh client just to immediately close it.
                # Reset to None forces the property to create a new one on next run,
                # preventing "Cannot send a request, as the client has been closed." errors.
                self._client.close()
                self._client = None
            try:
                self.save_events_cache()
            except Exception as error:
                # Must not prevent the wait before the next attempt
                self.log_exception(error, message="Failed to save the events cache")
            self.log(message=f"Stopped fetching {self.NAME} events", level="info")

        # Once the client is closed and the cache is saved
        if failed:
            self._backoff()
