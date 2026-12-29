import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from functools import cached_property
from itertools import batched
from typing import Any

import requests
from pydantic import Field
from requests.exceptions import HTTPError
from sekoia_automation.checkpoint import CheckpointDatetime
from sekoia_automation.connector import Connector, DefaultConnectorConfiguration

from secuserve_modules import SecuserveModule
from secuserve_modules.metrics import (
    EVENTS_LAG,
    FORWARD_EVENTS_DURATION,
    INCOMING_MESSAGES,
    OUTCOMING_EVENTS,
)

# The API never exposes events more recent than `now - PUBLICATION_DELAY`: filtering
# results need a couple of minutes to reach the database the API reads from.
PUBLICATION_DELAY = timedelta(seconds=120)

# The API caps the requested period to one hour. A wider window is silently
# truncated, so the connector walks the backlog one hour at a time.
MAX_TIME_RANGE = timedelta(hours=1)

# Bounds of the period are inclusive on both ends: the next window starts one
# second after the last one so that events are not collected twice.
WINDOW_STEP = timedelta(seconds=1)

TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


class ESecuremailEventsConfiguration(DefaultConnectorConfiguration):
    frequency: int = Field(60, ge=1, description="Batch frequency in seconds")
    chunk_size: int = Field(1000, ge=1, description="Max size of chunks for batch processing")


class ESecuremailEventsConnector(Connector):
    """
    Collect the filtering events of a domain protected by SECUSERVE e-securemail.

    Quick notes
    - Authentication is a bearer token, the per-domain SIEM API key
    - The period is driven by the connector through the `interval` parameter, and the
      served upper bound comes back in the `X-Query-End-Time` response header
    - `format=flat` answers NDJSON, one event per recipient and per line
    """

    module: SecuserveModule
    configuration: ESecuremailEventsConfiguration

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)

        self.cursor = CheckpointDatetime(
            path=self._data_path,
            start_at=timedelta(minutes=5),
            ignore_older_than=timedelta(days=7),
        )

    @cached_property
    def api_url(self) -> str:
        return f"{self.module.configuration.api_host.rstrip('/')}/siem/suivi"

    @cached_property
    def http_session(self) -> requests.Session:
        session = requests.Session()
        session.headers.update({"Authorization": f"Bearer {self.module.configuration.api_key}"})
        return session

    def next_time_range(self) -> tuple[datetime, datetime] | None:
        """
        Return the next period to collect, or None when the cursor already reached
        the most recent events the API is willing to serve.
        """
        start = self.cursor.offset
        end = min(start + MAX_TIME_RANGE, datetime.now(UTC) - PUBLICATION_DELAY)

        if end <= start:
            return None

        return start, end

    def collect_period(self, start: datetime, end: datetime) -> tuple[int, datetime]:
        """
        Forward the events of the period by chunks of `chunk_size`, as they are read
        from the response, and return how many were collected with the upper bound
        the API actually served. Only one chunk is held in memory at a time.
        """
        with self.http_session.get(
            self.api_url,
            params={
                "format": "flat",
                "interval": f"{start.strftime(TIME_FORMAT)}/{end.strftime(TIME_FORMAT)}",
            },
            stream=True,
            timeout=120,
        ) as response:
            if response.status_code == 401:
                raise HTTPError(
                    "Authentication failed: the SIEM API key is missing, invalid or the domain is disabled",
                    response=response,
                )

            response.raise_for_status()

            # the headers come before the body: an unusable bound fails the period
            # before anything is forwarded
            served_end = self.served_end(response, start, end)

            collected = 0
            for chunk in batched(self.read_events(response), self.configuration.chunk_size):
                INCOMING_MESSAGES.labels(intake_key=self.configuration.intake_key).inc(len(chunk))
                self.push_events(list(chunk))
                collected += len(chunk)

        return collected, served_end

    @staticmethod
    def read_events(response: requests.Response) -> Iterator[str]:
        """Yield the events of the NDJSON response, one per non-empty line."""
        for line in response.iter_lines():
            if line:
                # a single undecodable byte must not block the period forever
                yield line.decode("utf-8", errors="replace")

    @staticmethod
    def served_end(response: requests.Response, start: datetime, requested_end: datetime) -> datetime:
        """
        The API truncates the period it was asked for; `X-Query-End-Time` tells how
        far it actually went.

        The API truncates against its own clock: when it lags behind ours, the bound
        can fall before the start of the period, meaning nothing was served. The
        bound is then held just before the start so that the cursor never moves
        backwards and the period is asked for again.

        The API sends the header with every answer. Without a usable bound, the
        events are not forwarded and the cursor stays where it is: assuming the
        whole period was served could skip events, assuming nothing was served would
        forward the same events again at every cycle.
        """
        header = response.headers.get("X-Query-End-Time", "")

        try:
            served = datetime.fromtimestamp(int(float(header)), tz=UTC)
        except (ValueError, OverflowError, OSError) as error:
            raise ValueError(f"Unusable X-Query-End-Time header in the API answer: {header!r}") from error

        return min(max(served, start - WINDOW_STEP), requested_end)

    def push_events(self, chunk: list[str]) -> None:
        self.log(message=f"Forward {len(chunk)} events to the intake", level="info")
        event_ids = self.push_events_to_intakes(events=chunk)
        OUTCOMING_EVENTS.labels(intake_key=self.configuration.intake_key).inc(len(event_ids))

    def next_batch(self) -> bool:
        """
        Collect and forward the next period. Return True when the cursor is still
        behind and the next period can be collected right away.
        """
        time_range = self.next_time_range()
        if time_range is None:
            self.log(message="No new period to collect", level="info")
            return False

        start, end = time_range
        batch_start_time = time.time()

        # the cursor only moves once the whole period has been forwarded: if the
        # collection fails halfway, the period is asked for again
        collected, served_end = self.collect_period(start, end)
        if not collected:
            self.log(message="No events to forward", level="info")

        self.cursor.offset = served_end + WINDOW_STEP

        lag = (datetime.now(UTC) - served_end).total_seconds()
        EVENTS_LAG.labels(intake_key=self.configuration.intake_key).set(int(lag))
        FORWARD_EVENTS_DURATION.labels(intake_key=self.configuration.intake_key).observe(
            time.time() - batch_start_time
        )
        self.log(
            message=f"Collected {collected} events, lag is now {int(lag)} seconds",
            level="info",
        )

        # the API served nothing new (its clock or its database lags): wait for the next cycle
        if served_end < start:
            return False

        # the period was capped to one hour, so the backlog goes on after it: collect the
        # rest without waiting, including a last partial period. The bound comes from the
        # period computed before the collection, so a caught-up connector does not chase
        # the few seconds the collection itself took.
        return end - start >= MAX_TIME_RANGE

    def run(self) -> None:
        self.log(message="e-securemail events connector has started", level="info")

        while self.running:
            try:
                # keep collecting without waiting as long as we lag behind
                while self.running and self.next_batch():
                    pass
            except Exception as error:
                self.log_exception(error, message="Failed to forward events")

            time.sleep(self.configuration.frequency)

        self.log(message="e-securemail events connector has stopped", level="info")
