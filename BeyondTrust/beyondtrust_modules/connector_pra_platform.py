from datetime import datetime, timedelta, timezone
from typing import Generator

import requests
from cachetools import Cache, LRUCache
from pydantic import Field
from sekoia_automation.checkpoint import CheckpointTimestamp, TimeUnit
from sekoia_automation.connector import DefaultConnectorConfiguration

from . import BeyondTrustModule
from .connector_base import BeyondTrustBaseConnector
from .helpers import parse_session, parse_session_end_time, parse_session_list
from .metrics import EVENTS_LAG, INCOMING_MESSAGES


class BeyondTrustPRAPlatformConfiguration(DefaultConnectorConfiguration):
    frequency: int = Field(5 * 60, description="Batch frequency in seconds")


class BeyondTrustPRAPlatformConnector(BeyondTrustBaseConnector):
    module: BeyondTrustModule
    configuration: BeyondTrustPRAPlatformConfiguration
    NO_DATA_ERROR_MESSAGE = "No Support report information matching your chosen criteria is available."
    # Number of polls a session whose details cannot be fetched is tried before giving up
    MAX_SESSION_ATTEMPTS = 3
    # HTTP errors on the details of a session that are not related to this session
    GLOBAL_ERROR_STATUS_CODES = (401, 403, 429)

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)

        self.cursor = CheckpointTimestamp(
            time_unit=TimeUnit.SECOND,
            path=self._data_path,
            start_at=timedelta(days=1),
            ignore_older_than=timedelta(days=7),
        )
        self.from_date = self.cursor.offset
        self.sessions_cache: Cache = self.load_sessions_cache()

    def load_sessions_cache(self) -> Cache:
        result: LRUCache = LRUCache(maxsize=1000)

        with self.cursor._context as cache:
            sessions_ids = cache.get("sessions_cache", [])

        for session_id in sessions_ids:
            result[session_id] = 1

        return result

    def save_sessions_cache(self, sessions: Cache) -> None:
        with self.cursor._context as cache:
            cache["sessions_cache"] = list(sessions.keys())

    def load_sessions_to_retry(self) -> dict[str, int]:
        """Load the sessions whose details failed to be fetched, with their number of failed attempts."""
        with self.cursor._context as cache:
            return dict(cache.get("sessions_to_retry", {}))

    def save_sessions_to_retry(self, sessions: dict[str, int]) -> None:
        with self.cursor._context as cache:
            cache["sessions_to_retry"] = sessions

    def _postpone_session(self, session_id: str, sessions_to_retry: dict[str, int]) -> None:
        """Schedule a session to be fetched again at the next poll, until too many attempts failed."""
        attempts = sessions_to_retry.get(session_id, 0) + 1

        if attempts >= self.MAX_SESSION_ATTEMPTS:
            self.log(
                message=f"Giving up on the session {session_id} after {attempts} failed attempts",
                level="error",
            )
            sessions_to_retry.pop(session_id, None)
            # Remembered as done so that it is not retried while it remains in the listing window
            self.sessions_cache[session_id] = 1
            return

        self.log(
            message=f"Failed to fetch the details of the session {session_id}, it will be retried at the next poll",
            level="warning",
        )
        sessions_to_retry[session_id] = attempts

    def _parse_session_details(self, session_id: str, response: requests.Response) -> tuple[int | None, list] | None:
        """Parse the details of a session. Returns None if the details are an error or cannot be parsed."""
        if self._check_xml_error(response):
            return None

        try:
            return parse_session_end_time(response.content), parse_session(response.content)
        except Exception as error:
            self.log_exception(error, message=f"Failed to parse the details of the session {session_id}")
            return None

    def fetch_events(self) -> Generator[list, None, None]:
        most_recent_date_seen = self.from_date

        response = self.client.get_session_listing(most_recent_date_seen)
        if self._handle_response_error(response):
            return

        listed_sessions_ids: list[str]
        if "<error" in response.text and self.NO_DATA_ERROR_MESSAGE in response.text:
            EVENTS_LAG.labels(intake_key=self.configuration.intake_key).set(0)
            # Just no new sessions for the requested interval, but the failed sessions must still be retried
            listed_sessions_ids = []
        elif self._check_xml_error(response):
            EVENTS_LAG.labels(intake_key=self.configuration.intake_key).set(0)
            return
        else:
            listed_sessions_ids = parse_session_list(response.content)

        # The sessions that failed during the previous polls are retried first, even if they are no longer listed
        sessions_to_retry = self.load_sessions_to_retry()
        sessions_ids = list(sessions_to_retry) + [
            session_id for session_id in listed_sessions_ids if session_id not in sessions_to_retry
        ]

        try:
            for session_id in sessions_ids:
                if session_id in self.sessions_cache:
                    sessions_to_retry.pop(session_id, None)
                    continue

                response = self.client.get_session(session_id)
                if self._handle_response_error(response):
                    if response.status_code in self.GLOBAL_ERROR_STATUS_CODES:
                        # Authentication or rate limit issue: not related to this session, stop the poll
                        return

                    self._postpone_session(session_id, sessions_to_retry)
                    if response.status_code >= 500:
                        # The API may be unavailable: stop the poll, the session is retried at the next one
                        return

                    # Session-specific error (e.g. 404): go on with the other sessions
                    continue

                session_details = self._parse_session_details(session_id, response)
                if session_details is None:
                    self._postpone_session(session_id, sessions_to_retry)
                    continue

                session_end_time, parsed_events = session_details

                if session_end_time is not None and session_end_time > most_recent_date_seen:
                    most_recent_date_seen = session_end_time

                INCOMING_MESSAGES.labels(intake_key=self.configuration.intake_key).inc(len(parsed_events))
                yield parsed_events

                # Remember the session only once its events were forwarded
                self.sessions_cache[session_id] = 1
                sessions_to_retry.pop(session_id, None)
        finally:
            self.save_sessions_cache(self.sessions_cache)
            self.save_sessions_to_retry(sessions_to_retry)

        if most_recent_date_seen > self.from_date:
            self.from_date = most_recent_date_seen
            self.cursor.offset = most_recent_date_seen

            now = int(datetime.now(timezone.utc).timestamp())
            current_lag = now - most_recent_date_seen
            EVENTS_LAG.labels(intake_key=self.configuration.intake_key).set(current_lag)
