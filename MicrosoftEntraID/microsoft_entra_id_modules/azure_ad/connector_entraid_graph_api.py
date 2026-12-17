import asyncio
import time
from datetime import timedelta
from typing import Any

import httpx
from cachetools import Cache, LRUCache
from loguru import logger
from msgraph.generated.models.directory_audit import DirectoryAudit
from msgraph.generated.models.sign_in import SignIn
from sekoia_automation.aio.connector import AsyncConnector
from sekoia_automation.aio.helpers import get_or_create_event_loop
from sekoia_automation.checkpoint import CheckpointDatetime
from sekoia_automation.connector import Connector, DefaultConnectorConfiguration

from microsoft_entra_id_modules.graph_api.client import GraphApi

from .metrics import EVENTS_LAG, FORWARD_EVENTS_DURATION, OUTCOMING_EVENTS
from .module import AzureADModule

# Transient errors of the Graph HTTP client: TimeoutError, asyncio.TimeoutError and the httpx transport
# errors, i.e. timeouts (PoolTimeout, ConnectTimeout, ReadTimeout, WriteTimeout), network errors
# (ConnectError, ReadError, ...) and protocol errors such as an HTTP/2 GOAWAY sent by Graph
# (RemoteProtocolError "<ConnectionTerminated error_code:0, ...>").
GRAPH_TRANSIENT_EXCEPTIONS = (TimeoutError, asyncio.TimeoutError, httpx.TransportError)

# Number of consecutive transient errors reported as warnings before they are reported as errors
MAX_TRANSIENT_FAILURES_AS_WARNING = 3


class MicrosoftEntraIdGraphApiConnectorConfig(DefaultConnectorConfiguration):
    """Connector configuration."""

    frequency: int = 60
    chunk_size: int = 1000


class MicrosoftEntraIdGraphApiConnector(AsyncConnector):
    module: AzureADModule
    configuration: MicrosoftEntraIdGraphApiConnectorConfig

    def __init__(self, *args: Any, **kwargs: Any | None) -> None:
        super().__init__(*args, **kwargs)
        self.last_event_date_signin = CheckpointDatetime(
            path=self.data_path,
            start_at=timedelta(days=7),
            ignore_older_than=timedelta(days=7),
            subkey="signin_datetime",
        )

        self.last_event_date_directory = CheckpointDatetime(
            path=self.data_path,
            start_at=timedelta(days=7),
            ignore_older_than=timedelta(days=7),
            subkey="directory_datetime",
        )

        self.signin_cache = self.load_cache("signin", maxsize=500)
        self.directory_alerts_cache = self.load_cache("directory", maxsize=500)
        self._client: GraphApi | None = None
        self._consecutive_transient_failures = 0

    def load_cache(self, key: str, maxsize: int) -> Cache[str | None, bool]:
        context = self.last_event_date_signin._context if key == "signin" else self.last_event_date_directory._context

        # Optional only because stubs in graph api are bad
        result: LRUCache[str | None, bool] = LRUCache(maxsize=maxsize)

        with context as cache:
            events_ids = cache.get(key, [])

        for event_id in events_ids:
            result[event_id] = True

        return result

    def persist_cache(self, key: str) -> None:
        context = self.last_event_date_signin._context if key == "signin" else self.last_event_date_directory._context
        cache = self.signin_cache if key == "signin" else self.directory_alerts_cache

        with context as ctx:
            ctx[key] = list(cache.keys())

    @property
    def client(self) -> GraphApi:
        if not self._client:
            self._client = GraphApi(
                tenant_id=self.module.configuration.tenant_id,
                client_id=self.module.configuration.client_id,
                client_secret=self.module.configuration.client_secret,
            )

        return self._client

    def stop(self, *args: Any, **kwargs: Any | None) -> None:
        """
        Stop the connector.

        Temporary redefine the method to avoid known SDK issues.
        """
        super(Connector, self).stop(*args, **kwargs)

    async def _reset_graph_client(self) -> None:
        if self._client is not None:
            try:
                await self._client.close()
            finally:
                self._client = None

    async def _safe_reset_graph_client(self) -> None:
        try:
            await self._reset_graph_client()
        except Exception as reset_error:
            self.log(message=f"Failed to reset Graph client cleanly: {reset_error}", level="warning")

    async def run_directory(self) -> int:
        events: list[DirectoryAudit] = []
        total_events = 0
        new_offset = self.last_event_date_directory.offset
        async for event in self.client.get_directory_audit_logs(start_date=self.last_event_date_directory.offset):
            if not self.running:
                break

            if event.id in self.directory_alerts_cache:
                continue

            events.append(event)
            if len(events) >= self.configuration.chunk_size:
                total_events += len(await self.push_data_to_intakes([GraphApi.encode_log(event) for event in events]))

                for data in events:
                    new_offset = max(new_offset, data.activity_date_time)
                    self.directory_alerts_cache[data.id] = True

                self.last_event_date_directory.offset = new_offset
                self.persist_cache("directory")
                events = []

        if events:
            total_events += len(await self.push_data_to_intakes([GraphApi.encode_log(event) for event in events]))

            for data in events:
                new_offset = max(new_offset, data.activity_date_time)
                self.directory_alerts_cache[data.id] = True

            self.last_event_date_directory.offset = new_offset
            self.persist_cache("directory")

        return total_events

    async def run_signin(self) -> int:
        events: list[SignIn] = []
        total_events = 0
        new_offset = self.last_event_date_signin.offset
        async for event in self.client.get_signin_logs(start_date=self.last_event_date_signin.offset):
            if not self.running:
                break

            if event.id in self.signin_cache:
                continue

            events.append(event)
            if len(events) >= self.configuration.chunk_size:
                total_events += len(await self.push_data_to_intakes([GraphApi.encode_log(event) for event in events]))

                for data in events:
                    new_offset = max(new_offset, data.created_date_time)
                    self.signin_cache[data.id] = True

                self.last_event_date_signin.offset = new_offset
                self.persist_cache("signin")
                events = []

        if events:
            total_events += len(await self.push_data_to_intakes([GraphApi.encode_log(event) for event in events]))

            for data in events:
                new_offset = max(new_offset, data.created_date_time)
                self.signin_cache[data.id] = True

            self.last_event_date_signin.offset = new_offset
            self.persist_cache("signin")

        return total_events

    async def single_run(self) -> int:
        directory_results = await self.run_directory()
        signin_results = await self.run_signin()

        return directory_results + signin_results

    async def async_run(self) -> None:
        while self.running:
            try:
                processing_start = time.time()
                result = await self.single_run()
                self._consecutive_transient_failures = 0
                last_event_date_signin = self.last_event_date_signin.offset
                last_event_date_directory = self.last_event_date_directory.offset
                last_event_date = max(last_event_date_signin, last_event_date_directory)
                processing_end = time.time()

                EVENTS_LAG.labels(intake_key=self.configuration.intake_key).set(
                    processing_end - last_event_date.timestamp()
                )

                log_message = "No records to forward"
                if result > 0:
                    log_message = f"Pushed {result} records"

                self.log(message=log_message, level="info")
                OUTCOMING_EVENTS.labels(intake_key=self.configuration.intake_key).inc(result)

                processing_time = processing_end - processing_start
                FORWARD_EVENTS_DURATION.labels(intake_key=self.configuration.intake_key).observe(processing_time)
                logger.info(
                    "Processing took {processing_time} seconds",
                    processing_time=processing_time,
                )

                if result == 0:
                    await asyncio.sleep(self.configuration.frequency)

            except GRAPH_TRANSIENT_EXCEPTIONS as error:
                # The checkpoints only move forward once events are pushed: the next run resumes from them
                self._consecutive_transient_failures += 1
                level = (
                    "warning" if self._consecutive_transient_failures < MAX_TRANSIENT_FAILURES_AS_WARNING else "error"
                )
                self.log(
                    message=(
                        f"A transient error was raised by the Graph client ({type(error).__name__}: {error}), "
                        f"{self._consecutive_transient_failures} in a row, resetting Graph client"
                    ),
                    level=level,
                )
                await self._safe_reset_graph_client()
                await asyncio.sleep(self.configuration.frequency)

            except Exception as error:
                # Only an uninterrupted series of transient errors is escalated
                self._consecutive_transient_failures = 0
                self.log_exception(error, message=f"An exception occurred ({type(error).__name__})")

                # Reset client if HTTP transport is closed
                if "HTTP transport has already been closed" in str(error) or "transport" in str(error).lower():
                    self.log(message="Looks like http transport closed, resetting client....", level="warning")
                    await self._safe_reset_graph_client()

                await asyncio.sleep(self.configuration.frequency)

        if self._client:
            await self._client.close()

        if self._session:
            await self._session.close()

    def run(self) -> None:
        # Python 3.14 no longer creates a loop on asyncio.get_event_loop()
        loop = get_or_create_event_loop()
        loop.run_until_complete(self.async_run())
