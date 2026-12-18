from collections.abc import Generator
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from functools import cached_property
from typing import Any

import requests
from sekoia_automation.asset_connector.models.connector import AssetList
from sekoia_automation.asset_connector.models.ocsf.device import DeviceOCSFModel
from tenacity import RetryCallState, Retrying, stop_before_delay, stop_when_event_set, wait_exponential
from tenacity.wait import wait_base

from nozomi_networks.asset_connector.client import NozomiQueryClient, NozomiQueryStoppedError
from nozomi_networks.asset_connector.device_assets import NozomiDeviceAssetConnector
from nozomi_networks.asset_connector.exceptions import (
    AssetConnectorPushError,
    AssetConnectorStoppedError,
    RetryableStatusError,
)
from nozomi_networks.asset_connector.models import NozomiAsset

RETRYABLE_STATUS = {408, 429}


def raise_on_retryable_status(response: requests.Response, *args: Any, **kwargs: Any) -> None:
    if response.status_code in RETRYABLE_STATUS or response.status_code >= 500:
        raise RetryableStatusError(f"HTTP {response.status_code} from {response.url}", response=response)


def retry_after_seconds(value: str | None, now: datetime | None = None) -> float | None:
    """
    The delay asked by a `Retry-After` header, in seconds or as an HTTP date (RFC 9110),
    or None if the header is missing or invalid.
    """
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        date = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if date.tzinfo is None:
        date = date.replace(tzinfo=UTC)
    return max(0.0, (date - (now or datetime.now(UTC))).total_seconds())


class wait_retry_after(wait_base):
    """Wait for the `Retry-After` of a transient error answer, or fall back to `fallback`."""

    def __init__(self, fallback: wait_base) -> None:
        self.fallback = fallback

    def __call__(self, retry_state: RetryCallState) -> float:
        error = retry_state.outcome.exception() if retry_state.outcome else None
        if isinstance(error, RetryableStatusError) and error.response is not None:
            delay = retry_after_seconds(error.response.headers.get("Retry-After"))
            if delay is not None:
                # A zero or past Retry-After still waits the fallback: never re-post at once when rate limited
                return max(delay, self.fallback(retry_state))
        return self.fallback(retry_state)


class NozomiDeviceAssetSyncConnector(NozomiDeviceAssetConnector):
    """
    Variant of the device asset connector that runs a single, interruptible fetch
    cycle, so it can be driven by an action (e.g. on an on-premise runner).

    The assets are read sorted by `created_at`, so the checkpoint, the most recent
    `created_at` pushed and the IDs sharing it, is committed after each pushed batch:
    no asset left to read is older than it, and an interrupted cycle resumes from the
    last pushed batch.

    TODO: drop this class and use
    `sekoia_automation.asset_connector.AssetConnectorAction` once
    https://github.com/SEKOIA-IO/sekoia-automation-sdk/pull/291 is released.
    """

    # Maximum time spent retrying a push to Sekoia.io
    PUSH_RETRY_MAX_DELAY = 300

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.cycle_stats = {"fetched": 0, "pushed_batches": 0, "failed_batches": 0}
        self._cycle_complete = False
        # `created_at` of the assets read and not pushed yet, by asset ID
        self._created_at_ms: dict[str, int] = {}

    def _retry(self) -> Retrying:
        return Retrying(
            # Give up instead of waiting past the delay, e.g. for a `Retry-After` longer than the time left
            stop=stop_before_delay(self.PUSH_RETRY_MAX_DELAY) | stop_when_event_set(self._stop_event),
            wait=wait_retry_after(fallback=wait_exponential(multiplier=1, min=1, max=10)),
            # Wake up as soon as the connector is stopped, instead of sleeping the whole wait
            sleep=self._stop_event.wait,
            reraise=True,
        )

    # TODO: drop this override once the SDK retries transient error answers in `post_assets_to_api`
    @cached_property
    def _http_session(self) -> requests.Session:
        # The SDK only retries a push on exceptions: raise on transient error answers
        # so they go through `_retry` too, instead of failing the batch at once
        session = requests.Session()
        session.headers.update(self._http_header)
        session.hooks["response"].append(raise_on_retryable_status)
        return session

    @property
    def client(self) -> NozomiQueryClient:
        client = super().client
        # Stop between two Nozomi requests, e.g. while reading a large group of assets sharing a `created_at`
        client.should_stop = lambda: not self.running
        return client

    def iterate_assets(self) -> Generator[list[NozomiAsset], None, None]:
        for assets in super().iterate_assets():
            for asset in assets:
                # The client only yields assets with a valid `created_at`
                self._created_at_ms[asset.id] = NozomiQueryClient._created_at_ms(asset) or 0
            yield assets

    def update_checkpoint(self) -> None:
        # `post_assets_to_api` calls this method after each pushed batch: the pushed batch is
        # committed by `_commit_batch`, the checkpoint of the whole read only at the end of the cycle
        if self._cycle_complete:
            super().update_checkpoint()

    def _commit_batch(self, assets: list[DeviceOCSFModel]) -> None:
        """Move the checkpoint to the last asset of a pushed batch."""
        timestamp_ms, ids = self.checkpoint
        for asset in assets:
            # The device uid is the Nozomi asset ID
            uid = str(asset.device.uid)
            created_ms = self._created_at_ms.pop(uid)
            if timestamp_ms is None or created_ms > timestamp_ms:
                timestamp_ms, ids = created_ms, {uid}
            elif created_ms == timestamp_ms:
                ids.add(uid)
        with self.context as cache:
            cache["most_recent_created_at_ms"] = timestamp_ms
            cache["most_recent_ids"] = sorted(ids)

    def _ensure_running(self) -> None:
        if not self.running:
            raise AssetConnectorStoppedError()

    def asset_fetch_cycle(self) -> None:
        """Fetch assets from Nozomi and push them to Sekoia.io, once."""
        self.log(
            message=f"Starting a new asset fetch cycle for connector {self.connector_name}",
            level="info",
        )
        self.cycle_stats = {"fetched": 0, "pushed_batches": 0, "failed_batches": 0}
        self._latest_checkpoint = None
        self._push_failed = False
        self._cycle_complete = False
        self._created_at_ms = {}

        assets: list[DeviceOCSFModel] = []
        try:
            for asset in self.get_assets():
                # Check at each asset, not only before a push, to stop quickly once the connector is stopped
                self._ensure_running()

                assets.append(asset)
                self.cycle_stats["fetched"] += 1

                if len(assets) >= self.batch_size:
                    self._push_batch(assets)
                    assets = []
        except NozomiQueryStoppedError as error:
            raise AssetConnectorStoppedError() from error

        if assets:
            self._push_batch(assets)

        # Every asset has been read and pushed: commit the checkpoint of the whole read, which
        # also moves past the assets skipped at the end, and the cycle that had nothing to push
        self._cycle_complete = True
        self.update_checkpoint()

    def _push_batch(self, assets: list[DeviceOCSFModel]) -> None:
        # Check a second time before pushing the batch in case the connector has been stopped
        self._ensure_running()

        batch = AssetList(version=self.OCSF_SCHEMA_VERSION, items=assets)
        try:
            response = self.post_assets_to_api(batch, self.asset_connector_endpoint)
        except requests.RequestException as error:
            # The retries give up as soon as the connector is stopped: resume on the next run
            if not self.running:
                raise AssetConnectorStoppedError() from error
            # TODO: drop this guard once `Trigger.log` no longer raises in the SDK
            try:
                self.log_exception(error, message="Unable to push a batch of assets to Sekoia.io")
            except Exception as log_error:
                self.log(f"Unable to send the push error log: {log_error}", level="warning")
            response = None

        if response is None:
            # The SDK returns None on a timeout, also when the retries gave up because the connector was stopped
            if not self.running:
                raise AssetConnectorStoppedError()
            # Stop the cycle: the checkpoint must not move past the assets of this batch
            self.cycle_stats["failed_batches"] += 1
            raise AssetConnectorPushError()
        self.cycle_stats["pushed_batches"] += 1
        self._commit_batch(assets)
