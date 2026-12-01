from typing import Any

import requests
from sekoia_automation.asset_connector.models.connector import AssetList
from sekoia_automation.asset_connector.models.ocsf.device import DeviceOCSFModel
from tenacity import Retrying, stop_before_delay, stop_when_event_set, wait_exponential

from nozomi_networks.asset_connector.device_assets import NozomiDeviceAssetConnector
from nozomi_networks.asset_connector.exceptions import AssetConnectorPushError, AssetConnectorStoppedError


class NozomiDeviceAssetSyncConnector(NozomiDeviceAssetConnector):
    """
    Variant of the device asset connector that runs a single, interruptible fetch
    cycle, so it can be driven by an action (e.g. on an on-premise runner).

    Like the cloud connector, the checkpoint is only committed once every asset has
    been read and pushed: a stopped or failed cycle restarts from the previous
    checkpoint on the next run.

    TODO: drop this class and use
    `sekoia_automation.asset_connector.AssetConnectorAction` once
    https://github.com/SEKOIA-IO/sekoia-automation-sdk/pull/291 is released.
    """

    # Maximum time spent retrying a push to Sekoia.io
    PUSH_RETRY_MAX_DELAY = 300

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.cycle_stats = {"fetched": 0, "pushed_batches": 0, "failed_batches": 0}

    def _retry(self) -> Retrying:
        return Retrying(
            stop=stop_before_delay(self.PUSH_RETRY_MAX_DELAY) | stop_when_event_set(self._stop_event),
            wait=wait_exponential(multiplier=1, min=1, max=10),
            # Wake up as soon as the connector is stopped, instead of sleeping the whole wait
            sleep=self._stop_event.wait,
            reraise=True,
        )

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

        assets: list[DeviceOCSFModel] = []
        for asset in self.get_assets():
            # Check at each asset, not only before a push, to stop quickly once the connector is stopped
            self._ensure_running()

            assets.append(asset)
            self.cycle_stats["fetched"] += 1

            if len(assets) >= self.batch_size:
                self._push_batch(assets)
                assets = []

        if assets:
            self._push_batch(assets)

        # Every asset has been read and pushed: commit the checkpoint, also when there was nothing to push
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
            self.log_exception(error, message="Unable to push a batch of assets to Sekoia.io")
            response = None

        if response is None:
            # The SDK returns None on a timeout, also when the retries gave up because the connector was stopped
            if not self.running:
                raise AssetConnectorStoppedError()
            # Stop the cycle: the checkpoint must not move past the assets of this batch
            self.cycle_stats["failed_batches"] += 1
            raise AssetConnectorPushError()
        self.cycle_stats["pushed_batches"] += 1
