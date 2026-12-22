import hashlib
import json
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from functools import cached_property
from typing import Any

from dateutil.parser import isoparse
from sekoia_automation.asset_connector import AssetConnector
from sekoia_automation.asset_connector.models.connector import AssetList
from sekoia_automation.asset_connector.models.ocsf.base import Metadata, Product
from sekoia_automation.asset_connector.models.ocsf.device import (
    Device,
    DeviceDataObject,
    DeviceEnrichmentObject,
    DeviceOCSFModel,
    DeviceTypeId,
    DeviceTypeStr,
    NetworkInterface,
    OperatingSystem,
    OSTypeId,
    OSTypeStr,
)
from sekoia_automation.asset_connector.models.ocsf.group import Group
from sekoia_automation.asset_connector.models.ocsf.organization import Organization
from sekoia_automation.exceptions import AssetConnectorRateLimitError
from sekoia_automation.storage import PersistentJSON

from sophos_module.asset_connector.model import (
    SophosEndpoint,
    SophosEndpointsResponse,
)
from sophos_module.client import SophosApiClient
from sophos_module.client.auth import SophosApiAuthentication
from sophos_module.logging import get_logger

# per-item and cache diagnostics go to the pod logs only: the connector logs (self.log) are shown to the user
logger = get_logger()


class SophosDeviceAssetConnector(AssetConnector):
    """
    Asset connector for Sophos EDR devices.
    Collects endpoint devices from the Sophos Central API
    """

    PRODUCT_NAME: str = "Sophos EDR"
    PRODUCT_VERSION: str = "N/A"
    OCSF_VERSION: str = "1.6.0"
    PAGE_SIZE: int = 500
    ERROR_RETRY_DELAY: int = 60  # seconds

    # Cache deduplication constants
    CACHE_MAX_AGE_DAYS: int = 7
    MAX_CACHE_SIZE: int = 100_000

    # OCSF Constants
    ACTIVITY_ID: int = 2
    ACTIVITY_NAME: str = "Collect"
    CATEGORY_NAME: str = "Discovery"
    CATEGORY_UID: int = 5
    CLASS_NAME: str = "Device Inventory Info"
    CLASS_UID: int = 5001
    TYPE_NAME: str = "Device Inventory Info: Collect"
    TYPE_UID: int = 500102

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.context = PersistentJSON("context.json", self._data_path)
        self._latest_time: str | None = None
        self._sent_ids: dict[str, dict[str, str]] = {}
        self._undelivered_ids: set[str] = set()
        self._batches_posted = 0
        self._batches_accepted = 0
        self._cycle_running = False
        self._listing_complete = False

    @property
    def last_seen_cursor(self) -> str | None:
        with self.context as cache:
            return cache.get("last_seen_cursor") or None

    @staticmethod
    def _compute_fingerprint(endpoint: SophosEndpoint) -> str:
        """
        Compute a SHA-256 fingerprint of inventory-significant fields.
        Fields that change without a real inventory change (lastSeenAt, registeredAt)
        are intentionally excluded so that heartbeat-only updates are suppressed.
        """
        relevant: dict[str, Any] = {
            "hostname": endpoint.hostname,
            "type": endpoint.type,
            "os": endpoint.os.model_dump() if endpoint.os else None,
            "ipv4Addresses": sorted(endpoint.ipv4Addresses),
            "ipv6Addresses": sorted(endpoint.ipv6Addresses),
            "macAddresses": sorted(endpoint.macAddresses),
            "health_overall": endpoint.health.overall if endpoint.health else None,
            "tamperProtectionEnabled": endpoint.tamperProtectionEnabled,
            "tenant_id": endpoint.tenant.id if endpoint.tenant else None,
            "isolation_status": endpoint.isolation.status if endpoint.isolation else None,
            "isolation_adminIsolated": endpoint.isolation.adminIsolated if endpoint.isolation else None,
            "cloud_instanceId": (
                SophosDeviceAssetConnector._identifier_or_none(endpoint.cloud.instanceId) if endpoint.cloud else None
            ),
        }

        try:
            blob = json.dumps(relevant, sort_keys=True).encode()
        except TypeError as e:
            raise TypeError(
                f"Failed to serialize fingerprint for endpoint '{endpoint.id}': {e}. "
                f"A non-serializable value was found in: {relevant}"
            ) from e
        return hashlib.sha256(blob).hexdigest()

    def _load_sent_ids(self) -> None:
        """Load the fingerprint cache from persistent context, pruning stale entries."""
        with self.context as cache:
            raw = cache.get("sent_ids") or {}

        if not isinstance(raw, dict):
            raw = {}

        cutoff: datetime = datetime.now(tz=UTC) - timedelta(days=self.CACHE_MAX_AGE_DAYS)

        pruned: dict[str, dict[str, str]] = {}
        for device_id, entry in raw.items():
            ts = datetime.fromisoformat(entry["cached_at"])
            if ts >= cutoff:
                pruned[device_id] = entry

        if len(pruned) > self.MAX_CACHE_SIZE:
            pruned = dict(
                sorted(pruned.items(), key=lambda kv: kv[1].get("cached_at", ""), reverse=True)[: self.MAX_CACHE_SIZE]
            )

        self._sent_ids = pruned
        logger.debug(f"Dedup cache loaded - entries={len(self._sent_ids)} (evicted={len(raw) - len(self._sent_ids)})")

    def _save_sent_ids(self) -> None:
        """Persist the fingerprint cache back to context.json."""
        if len(self._sent_ids) > self.MAX_CACHE_SIZE:
            self._sent_ids = dict(
                sorted(
                    self._sent_ids.items(),
                    key=lambda kv: kv[1].get("cached_at", ""),
                    reverse=True,
                )[: self.MAX_CACHE_SIZE]
            )
            logger.debug(f"Dedup cache trimmed to {self.MAX_CACHE_SIZE} entries before save")
        with self.context as cache:
            cache["sent_ids"] = self._sent_ids
        logger.debug(f"Dedup cache saved - entries={len(self._sent_ids)}")

    @cached_property
    def client(self) -> SophosApiClient:
        cfg = self.module.configuration
        auth = SophosApiAuthentication(
            api_host=cfg.api_host,
            authorization_url=cfg.oauth2_authorization_url,
            client_id=cfg.client_id,
            client_secret=cfg.client_secret,
        )
        return SophosApiClient(auth=auth)

    @cached_property
    def metadata(self) -> Metadata:
        return Metadata(
            product=Product(name=self.PRODUCT_NAME, version=self.PRODUCT_VERSION),
            version=self.OCSF_VERSION,
        )

    @staticmethod
    def _parse_ts(ts: str | None) -> float | None:
        if not ts:
            return None
        try:
            return isoparse(ts).timestamp()
        except ValueError, AttributeError:
            return None

    @staticmethod
    def _normalize_mac(mac: str | None) -> str | None:
        if not mac:
            return None
        return mac.replace("-", ":").upper()

    def _get_os(self, endpoint: SophosEndpoint) -> OperatingSystem:
        """Map Sophos os object to OCSF OperatingSystem."""
        os_data = endpoint.os
        platform: str = (os_data.platform or "").lower() if os_data else ""
        os_name: str | None = os_data.name if os_data else None

        _mapping: dict[str, tuple[OSTypeId, OSTypeStr]] = {
            "windows": (OSTypeId.WINDOWS, OSTypeStr.WINDOWS),
            "linux": (OSTypeId.LINUX, OSTypeStr.LINUX),
            "macos": (OSTypeId.MACOS, OSTypeStr.MACOS),
            "android": (OSTypeId.ANDROID, OSTypeStr.ANDROID),
        }

        type_id, type_str = _mapping.get(platform, (OSTypeId.UNKNOWN, OSTypeStr.UNKNOWN))
        return OperatingSystem(name=os_name, type=type_str, type_id=type_id)

    @staticmethod
    def _get_device_type(endpoint: SophosEndpoint) -> tuple[DeviceTypeId, DeviceTypeStr]:
        """Map Sophos endpoint type (computer / server) to OCSF device type."""
        ep_type: str = (endpoint.type or "").lower()
        if ep_type == "server":
            return DeviceTypeId.SERVER, DeviceTypeStr.SERVER
        if ep_type == "computer":
            return DeviceTypeId.DESKTOP, DeviceTypeStr.DESKTOP
        return DeviceTypeId.UNKNOWN, DeviceTypeStr.UNKNOWN

    @staticmethod
    def _get_network_interfaces(endpoint: SophosEndpoint) -> list[NetworkInterface] | None:
        """Build NetworkInterface list from ipv4, ipv6 and mac addresses."""
        ipv4_list = endpoint.ipv4Addresses
        ipv6_list = endpoint.ipv6Addresses
        mac_list = endpoint.macAddresses
        hostname = endpoint.hostname

        interfaces: list[NetworkInterface] = []

        for idx, ip in enumerate(ipv4_list):
            mac = mac_list[idx] if idx < len(mac_list) else None
            interfaces.append(
                NetworkInterface(
                    hostname=hostname if idx == 0 else None,
                    ip=ip,
                    mac=SophosDeviceAssetConnector._normalize_mac(mac),
                    name=f"eth{idx}",
                )
            )

        for idx, ip6 in enumerate(ipv6_list):
            mac_idx = len(ipv4_list) + idx
            mac = mac_list[mac_idx] if mac_idx < len(mac_list) else None
            interfaces.append(
                NetworkInterface(
                    ip=ip6,
                    mac=SophosDeviceAssetConnector._normalize_mac(mac),
                    name=f"eth{mac_idx}",
                )
            )

        return interfaces if interfaces else None

    @staticmethod
    def _is_compliant(endpoint: SophosEndpoint) -> bool | None:
        """
        Determine compliance based on Sophos health.overall field:
          good  → True
          bad   → False
          other → None (unknown)
        """
        overall: str = (endpoint.health.overall or "").lower() if endpoint.health else ""
        if overall == "good":
            return True
        if overall in ("bad", "suspicious"):
            return False
        return None

    @staticmethod
    def _get_firewall_status(endpoint: SophosEndpoint) -> str | None:
        """
        Sophos does not expose a direct firewall field.
        We infer from tamperProtectionEnabled as a proxy.
        """
        if endpoint.tamperProtectionEnabled is True:
            return "Enabled"
        if endpoint.tamperProtectionEnabled is False:
            return "Disabled"
        return None

    @staticmethod
    def _get_organization(endpoint: SophosEndpoint) -> Organization | None:
        if endpoint.tenant and endpoint.tenant.id:
            return Organization(uid=endpoint.tenant.id, name=endpoint.tenant.id)
        return None

    def _get_enrichments(self, endpoint: SophosEndpoint) -> list[DeviceEnrichmentObject] | None:
        """Build enrichment objects from Sophos-specific fields."""
        firewall_status = self._get_firewall_status(endpoint)

        device_data = DeviceDataObject(
            Firewall_status=firewall_status,
        )

        return [
            DeviceEnrichmentObject(
                name="compliance",
                value="hygiene",
                data=device_data,
            )
        ]

    def _get_groups(self, endpoint: SophosEndpoint) -> list[Group] | None:
        """Get Groups from Sophos"""
        if not endpoint.group or not endpoint.group.name:
            return None
        return [Group(uid=endpoint.group.id, name=endpoint.group.name)]

    @staticmethod
    def _is_trusted(endpoint: SophosEndpoint) -> bool | None:
        overall: str = (endpoint.health.overall or "").lower() if endpoint.health else ""
        isolation_status: str = (endpoint.isolation.status or "").lower() if endpoint.isolation else ""
        tamper_enabled = endpoint.tamperProtectionEnabled

        if isolation_status == "isolated":
            return False
        if overall == "good" and tamper_enabled is True:
            return True
        if overall in ("bad", "suspicious"):
            return False
        return None

    def map_device_fields(self, endpoint: SophosEndpoint) -> DeviceOCSFModel | None:
        """
        Map a Sophos endpoint to an OCSF DeviceOCSFModel.
        Returns None if mandatory fields are missing.
        """
        uid = endpoint.id
        hostname = endpoint.hostname

        if not uid:
            logger.warning("Skipping endpoint: missing id", data=str(endpoint)[:1000])
            return None
        if not hostname:
            logger.warning("Skipping endpoint: missing hostname", id=uid)
            return None

        type_id, type_str = self._get_device_type(endpoint)
        os = self._get_os(endpoint)
        interfaces = self._get_network_interfaces(endpoint)
        org = self._get_organization(endpoint)
        enrichments = self._get_enrichments(endpoint)
        is_compliant = self._is_compliant(endpoint)
        groups = self._get_groups(endpoint)

        # Primary IP: prefer IPv4, fallback to IPv6
        primary_ip: str | None = (
            endpoint.ipv4Addresses[0]
            if endpoint.ipv4Addresses
            else (endpoint.ipv6Addresses[0] if endpoint.ipv6Addresses else None)
        )

        # Cloud region
        region: str | None = endpoint.cloud.provider if endpoint.cloud else None
        instance_uid: str | None = self._identifier_or_none(endpoint.cloud.instanceId if endpoint.cloud else None)

        # Associated person (user)
        person_name: str | None = endpoint.associatedPerson.name if endpoint.associatedPerson else None

        # Timestamps
        last_seen_ts = self._parse_ts(endpoint.lastSeenAt)
        registered_ts = self._parse_ts(endpoint.registeredAt)

        # Event time: prefer lastSeenAt, fallback to registeredAt, then now
        event_time = last_seen_ts or registered_ts or datetime.now(tz=UTC).timestamp()

        device = Device(
            type_id=type_id,
            type=type_str,
            uid=uid,
            os=os,
            hostname=hostname,
            created_time=registered_ts,
            first_seen_time=registered_ts,
            desc=person_name,
            groups=groups,
            is_compliant=is_compliant,
            name=hostname,
            ip=primary_ip,
            network_interfaces=interfaces,
            org=org,
            region=region,
            instance_uid=instance_uid,
            is_managed=True,
            is_trusted=self._is_trusted(endpoint),
            last_seen_time=last_seen_ts,
        )

        return DeviceOCSFModel(
            activity_id=self.ACTIVITY_ID,
            activity_name=self.ACTIVITY_NAME,
            category_name=self.CATEGORY_NAME,
            category_uid=self.CATEGORY_UID,
            class_name=self.CLASS_NAME,
            class_uid=self.CLASS_UID,
            type_name=self.TYPE_NAME,
            type_uid=self.TYPE_UID,
            severity="Informational",
            severity_id=1,
            time=event_time,
            metadata=self.metadata,
            device=device,
            enrichments=enrichments,
        )

    def _iter_endpoints(self) -> Generator[SophosEndpoint]:
        params: dict[str, Any] = {
            "pageSize": self.PAGE_SIZE,
            "view": "full",
        }

        if self.last_seen_cursor:
            params["lastSeenAfter"] = self.last_seen_cursor

        self._listing_complete = False
        while self.running:
            response = self.client.list_endpoints(params)
            response.raise_for_status()
            data: SophosEndpointsResponse = SophosEndpointsResponse.model_validate(response.json())

            for item in data.items:
                if item.lastSeenAt:
                    if self._latest_time is None or item.lastSeenAt > self._latest_time:
                        self._latest_time = item.lastSeenAt
                yield item

            next_key: str | None = data.pages.nextKey if data.pages else None
            if not next_key:
                self._listing_complete = True
                break
            params["pageFromKey"] = next_key

    # Values products put in place of an identifier they do not know
    PLACEHOLDER_IDENTIFIERS = frozenset({"n/a", "none", "not applicable", "not specified", "null", "unknown"})

    @classmethod
    def _identifier_or_none(cls, value: str | None) -> str | None:
        """Return the identifier without surrounding spaces, None when it is empty or a placeholder."""
        value = (value or "").strip()
        if not value.strip("0-") or value.lower() in cls.PLACEHOLDER_IDENTIFIERS:
            return None
        return value

    def get_mapped_fields(self) -> dict[str, str]:
        """Return the Sophos → OCSF field mapping for schema-change fingerprinting."""
        return {
            "hostname": "device.hostname",
            "type": "device.type",
            "os.platform": "device.os.type",
            "os.name": "device.os.name",
            "ipv4Addresses": "device.network_interfaces.ip",
            "ipv6Addresses": "device.network_interfaces.ip",
            "macAddresses": "device.network_interfaces.mac",
            "health.overall": "device.is_compliant",
            "tamperProtectionEnabled": "enrichments.data.Firewall_status",
            "tenant.id": "device.org.uid",
            "isolation.status": "device.is_trusted",
            "group.name": "device.groups",
            "cloud.provider": "device.region",
            "cloud.instanceId": "device.instance_uid",
            "associatedPerson.name": "device.desc",
            "lastSeenAt": "device.last_seen_time",
            "registeredAt": "device.created_time",
        }

    def reset_checkpoint(self) -> None:
        """Clear the cursor and dedup cache so all devices are re-fetched from scratch."""
        with self.context as cache:
            cache.pop("last_seen_cursor", None)
            cache.pop("sent_ids", None)
        self._latest_time = None
        self._sent_ids = {}
        self.log("Checkpoint reset - full device re-fetch will occur on next cycle", level="info")

    def asset_fetch_cycle(self) -> None:
        """Run a cycle, then move the cursor only if every page was read and every batch accepted.

        The SDK updates the checkpoint after each accepted batch and goes on after a refused one, so the
        endpoints of a refused batch would never be sent again.
        """
        self._batches_posted = self._batches_accepted = 0
        self._undelivered_ids = set()
        self._latest_time = None
        self._cycle_running = True
        try:
            super().asset_fetch_cycle()
        except AssetConnectorRateLimitError:
            self._end_cycle()
            raise
        except Exception:
            self._end_cycle()
            # The SDK starts the next cycle at once after an error
            self._stop_event.wait(min(self.ERROR_RETRY_DELAY, self.frequency))
            raise
        self._end_cycle()

        if self._batches_accepted < self._batches_posted:
            self.log(
                f"{self._batches_posted - self._batches_accepted} of {self._batches_posted} batches were not "
                "accepted, the checkpoint is kept and the next cycle sends their devices again",
                level="warning",
            )
            self._stop_event.wait(self.frequency)
        elif self._listing_complete:
            self.update_checkpoint()

    def _end_cycle(self) -> None:
        """Save the dedup cache without the devices that were not delivered."""
        self._cycle_running = False
        for device_id in self._undelivered_ids:
            self._sent_ids.pop(device_id, None)
        self._save_sent_ids()

    def post_assets_to_api(self, assets: AssetList, asset_connector_api_url: str) -> dict[str, str] | None:
        """Post a batch and note its devices as delivered when it is accepted."""
        self._batches_posted += 1
        accepted_before = self._batches_accepted
        response: dict[str, str] | None = super().post_assets_to_api(assets, asset_connector_api_url)
        if self._batches_accepted > accepted_before:
            self._undelivered_ids.difference_update(
                asset.device.uid for asset in assets.items if isinstance(asset, DeviceOCSFModel)
            )
        return response

    def update_checkpoint(self) -> None:
        """Store the latest date seen. During a cycle, only count the accepted batch."""
        if self._cycle_running:
            self._batches_accepted += 1
            return

        if self._latest_time:
            with self.context as cache:
                cache["last_seen_cursor"] = self._latest_time
            logger.debug(f"Checkpoint updated successfully - New timestamp: {self._latest_time}")
        else:
            logger.debug("No checkpoint update needed - No new timestamp available")

    def get_assets(self) -> Generator[DeviceOCSFModel]:
        """Main entry point: yield all Sophos device assets as OCSF models."""
        self.log("Starting Sophos device asset collection", level="info")
        self._load_sent_ids()
        total = 0
        skipped = 0
        deduplicated = 0

        try:
            for endpoint in self._iter_endpoints():
                # map first: endpoints without id or hostname are skipped
                mapped = self.map_device_fields(endpoint)
                if mapped is None:
                    skipped += 1
                    continue

                try:
                    current_fp = self._compute_fingerprint(endpoint)
                except TypeError as exc:
                    logger.warning(f"Skipping endpoint '{endpoint.id}': fingerprint serialization failed - {exc}")
                    skipped += 1
                    continue

                device_id = mapped.device.uid
                cached = self._sent_ids.get(device_id)
                if cached is not None and cached["fingerprint"] == current_fp:
                    deduplicated += 1
                    continue

                total += 1
                self._sent_ids[device_id] = {
                    "fingerprint": current_fp,
                    "cached_at": datetime.now(tz=UTC).isoformat(),
                }
                self._undelivered_ids.add(device_id)
                yield mapped
        except Exception as exc:
            self.log(
                f"Asset collection failed - collected={total}, skipped={skipped}, "
                f"deduplicated={deduplicated}, error={exc}",
                level="error",
            )
            raise
        finally:
            # During a cycle, the cache is saved at the end, without the devices of the refused batches
            if not self._cycle_running:
                self._save_sent_ids()

        self.log(
            f"Sophos device asset collection complete - total={total}, skipped={skipped}, deduplicated={deduplicated}",
            level="info",
        )
