import hashlib
import time
from abc import abstractmethod
from collections.abc import Generator
from typing import Any

from google.auth.exceptions import RefreshError
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from sekoia_automation.asset_connector import AssetConnector
from sekoia_automation.asset_connector.models.connector import AssetList, DefaultAssetConnectorConfiguration
from sekoia_automation.storage import PersistentJSON

# Retries of 429, 5xx and rate limit 403 answers, with exponential backoff
NUM_RETRIES = 5
RATE_LIMIT_REASONS = {"userRateLimitExceeded", "rateLimitExceeded"}


def is_access_denied(error: Exception) -> bool:
    """True for a missing delegation scope or administrator privilege, False for a transient error."""
    if isinstance(error, RefreshError):
        return not error.retryable
    if isinstance(error, HttpError) and error.status_code in (401, 403):
        reasons = {detail.get("reason") for detail in error.error_details or [] if isinstance(detail, dict)}
        return not reasons & RATE_LIMIT_REASONS
    return False


class GoogleWorkspaceAssetConnectorConfiguration(DefaultAssetConnectorConfiguration):
    admin_mail: str


class GoogleWorkspaceAssetConnector(AssetConnector):
    """
    Collect Google Workspace assets that Google cannot filter by modification date.

    Every cycle lists all assets and yields only those whose OCSF output changed since
    the previous cycle, tracked as a fingerprint per asset uid in `<KIND>_context.json`.
    """

    configuration: GoogleWorkspaceAssetConnectorConfiguration

    # OCSF object holding the asset: `user` or `device`
    KIND: str
    # Field identifying an asset in the Google response
    ID_FIELD: str
    # OCSF fields left out of the change detection
    FINGERPRINT_EXCLUDE: set[str] = set()

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.context = PersistentJSON(f"{self.KIND}_context.json", self._data_path)
        self._known_key = f"known_{self.KIND}s"
        self._fingerprints: dict[str, str] = {}
        self._listing_complete = False
        self._pending = False

    @abstractmethod
    def _raw_assets(self) -> Generator[dict[str, Any], None, None]:
        """List every asset as returned by Google."""

    @abstractmethod
    def _map(self, raw_asset: dict[str, Any]) -> Any:
        """Map one asset to its OCSF model, None when it has no usable hostname."""

    def _build_service(self, name: str, version: str, scope: str) -> Any:
        """Google API client acting as the configured Google Workspace administrator."""
        credentials = service_account.Credentials.from_service_account_info(
            self.module.configuration["credentials"], scopes=[scope]
        )
        return build(
            name,
            version,
            credentials=credentials.with_subject(self.configuration.admin_mail),
            cache_discovery=False,
        )

    def asset_fetch_cycle(self) -> None:
        """
        Run one cycle per `frequency`.

        The SDK waits only after a cycle without changes. Users log in and devices sync all day,
        so a large domain always has changes and would be listed again without any pause.
        """
        started = time.monotonic()
        super().asset_fetch_cycle()
        self._stop_event.wait(max(0.0, self.frequency - (time.monotonic() - started)))

    def _list(self, resource: Any, key: str, **params: Any) -> Generator[dict[str, Any], None, None]:
        page_token = None
        while self.running:
            response = resource.list(pageToken=page_token, **params).execute(num_retries=NUM_RETRIES)
            yield from response.get(key, [])
            page_token = response.get("nextPageToken")
            if not page_token:
                return

    def get_assets(self) -> Generator[Any, None, None]:
        """Yield the assets that are new or changed since the previous cycle."""
        with self.context as cache:
            known: dict[str, str] = cache.get(self._known_key, {})
        self._fingerprints = {}
        self._listing_complete = False
        self._pending = False
        changed = 0
        skipped = 0
        without_hostname = 0

        try:
            for raw_asset in self._raw_assets():
                try:
                    asset = self._map(raw_asset)
                except Exception as error:
                    skipped += 1
                    self.log(
                        f"Skipping Google Workspace {self.KIND} {raw_asset.get(self.ID_FIELD)}: {error!r}",
                        level="warning",
                    )
                    continue
                if asset is None:
                    without_hostname += 1
                    continue

                uid = getattr(asset, self.KIND).uid
                fingerprint = hashlib.sha256(
                    asset.model_dump_json(exclude=self.FINGERPRINT_EXCLUDE, exclude_none=True).encode()
                ).hexdigest()[:16]
                # Set before the yield: the SDK checkpoints a full batch before resuming the generator
                self._fingerprints[uid] = fingerprint
                if known.get(uid) != fingerprint:
                    changed += 1
                    self._pending = True
                    yield asset
            self._listing_complete = self.running
        # Logged, not re-raised: the SDK run() would restart the cycle immediately, with no backoff.
        # The checkpoint stays in merge mode since _listing_complete is still False.
        except Exception as error:
            if is_access_denied(error):
                self.log(f"Google Workspace {self.KIND}s access denied: {error!r}", level="error")
            else:
                self.log_exception(error, message=f"Failed to list Google Workspace {self.KIND}s")

        # No push follows when every yielded asset was already checkpointed: save the snapshot here
        if self._listing_complete and not self._pending:
            self.update_checkpoint()
        if without_hostname:
            self.log(
                f"{without_hostname} Google Workspace {self.KIND}s without a usable hostname not collected",
                level="info",
            )
        self.log(
            f"{changed} new or changed {self.KIND}s, {skipped} skipped, out of {len(self._fingerprints)} listed",
            level="info",
        )

    def post_assets_to_api(self, assets: AssetList, asset_connector_api_url: str) -> dict[str, str] | None:
        """Push a batch; on failure forget its fingerprints so a later checkpoint does not mark its assets known."""
        response = super().post_assets_to_api(assets, asset_connector_api_url)
        if response is None:
            for asset in assets.items:
                self._fingerprints.pop(getattr(asset, self.KIND).uid, None)
        return response

    def update_checkpoint(self) -> None:
        """Save the fingerprints of the assets listed so far."""
        with self.context as cache:
            # Once every asset was listed, the snapshot replaces the cache and drops deleted assets
            known = {} if self._listing_complete else cache.get(self._known_key, {})
            cache[self._known_key] = {**known, **self._fingerprints}
        self._pending = False

    def reset_checkpoint(self) -> None:
        """Forget every fingerprint so the next cycle pushes all assets."""
        with self.context as cache:
            cache.pop(self._known_key, None)
        self._fingerprints = {}
        self._listing_complete = False
        self._pending = False
        self.log(f"Google Workspace {self.KIND}s checkpoint reset", level="info")
