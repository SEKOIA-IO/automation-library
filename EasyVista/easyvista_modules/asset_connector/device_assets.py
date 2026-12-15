import hashlib
import time
from collections import Counter
from collections.abc import Generator
from datetime import UTC, datetime
from functools import cached_property
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlsplit

import requests
from pydantic import ValidationError
from sekoia_automation.asset_connector import AssetConnector
from sekoia_automation.asset_connector.models.connector import AssetList, DefaultAssetConnectorConfiguration
from sekoia_automation.asset_connector.models.ocsf.base import Metadata, Product
from sekoia_automation.asset_connector.models.ocsf.device import (
    Device,
    DeviceDataObject,
    DeviceEnrichmentObject,
    DeviceOCSFModel,
    DeviceTypeId,
    DeviceTypeStr,
    GeoLocation,
)
from sekoia_automation.asset_connector.models.ocsf.group import Group
from sekoia_automation.exceptions import AssetConnectorRateLimitError
from sekoia_automation.storage import PersistentJSON
from sekoia_automation_models.hostname import build_fqdn, split_hostname

from easyvista_modules.action_base import EasyVistaHttpMixin
from easyvista_modules.asset_connector.models import EasyVistaAsset

KNOWN_DEVICES_KEY = "known_devices"
PAGE_SIZE = 100

METADATA = Metadata(product=Product(name="EasyVista Service Manager", vendor_name="EasyVista"), version="1.5.0")

# The default field set of GET /assets lacks NETWORK_IDENTIFIER
ASSET_FIELDS = tuple(EasyVistaAsset.model_fields)


def _validation_summary(error: ValidationError) -> str:
    """The fields and reasons of a validation error, without the rejected values (they can hold personal data)."""
    return "; ".join(
        f"{'.'.join(str(part) for part in detail['loc'])}: {detail['msg']}"
        for detail in error.errors(include_input=False, include_url=False)
    )


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except TypeError, ValueError:
        return None


class EasyVistaDeviceAssetConnectorConfiguration(DefaultAssetConnectorConfiguration):
    search: str | None = None


class EasyVistaDeviceAssetConnector(EasyVistaHttpMixin, AssetConnector):
    """
    Collect the devices of the EasyVista Service Manager asset inventory.

    GET /assets also returns licenses and contracts: only assets with a network identifier usable as
    hostname are devices. Removed or recycled assets are skipped; they are not withdrawn from Sekoia.io,
    because the OCSF device model has no status to report a deletion with.

    Dates follow the locale of the API user, so no date filter is used: every cycle lists all assets
    and yields only those whose OCSF output changed, tracked as a fingerprint per asset id. A fingerprint
    is saved only once its device is accepted by Sekoia.io, or dropped because Sekoia.io refuses it.
    """

    configuration: EasyVistaDeviceAssetConnectorConfiguration

    # Sekoia.io refuses these pushes whatever the number of attempts: the refused device is dropped
    REFUSED_PUSH_STATUSES: ClassVar[frozenset[int]] = frozenset({400, 413, 422})
    # Wait after a failed cycle, doubled per previous failure and capped to the frequency
    ERROR_BACKOFF: ClassVar[int] = 60

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.context = PersistentJSON("device_context.json", self.data_path)
        # Fingerprints that can be saved: unchanged devices, and devices accepted or dropped by Sekoia.io
        self._confirmed: dict[str, str] = {}
        # Fingerprints of the devices yielded and not pushed yet
        self._in_flight: dict[str, str] = {}
        # Fingerprints of the batch being pushed: confirmed by update_checkpoint() when the push succeeds
        self._pushing: dict[str, str] = {}
        self._listing_complete = False
        self._cycle_failed = False
        self._changed = 0
        self._consecutive_failures = 0
        self._last_push_status: int | None = None
        self._skipped: Counter[str] = Counter()

    def error(self, message: str) -> None:
        # EasyVistaHttpMixin reports API errors here: an error ends the listing, the cycle keeps its checkpoint
        raise RuntimeError(message)

    @staticmethod
    def _timestamp(value: datetime | None) -> float | None:
        return value.timestamp() if value else None

    @staticmethod
    def map_fields(asset: EasyVistaAsset) -> DeviceOCSFModel | None:
        """Map an asset to an OCSF device, None when it has no usable hostname."""
        hostname, domain = split_hostname(asset.NETWORK_IDENTIFIER)
        if not hostname:
            return None
        # A domain that does not form a valid DNS name with the hostname (e.g. an empty label) is left out
        fqdn = build_fqdn(hostname, domain)
        if not fqdn:
            domain = None

        is_server = asset.SERVER_TYPE_ID is not None
        catalog = asset.CATALOG_ASSET
        first_seen = EasyVistaDeviceAssetConnector._timestamp(asset.INSTALLATION_DATE or asset.ENTRY_DATE)
        city = asset.LOCATION.CITY if asset.LOCATION else None
        email = asset.EMPLOYEE.E_MAIL if asset.EMPLOYEE else None

        device = Device(
            type=DeviceTypeStr.SERVER if is_server else DeviceTypeStr.UNKNOWN,
            type_id=DeviceTypeId.SERVER if is_server else DeviceTypeId.UNKNOWN,
            uid=asset.ASSET_ID,
            hostname=hostname,
            domain=domain,
            name=asset.NETWORK_IDENTIFIER,
            desc=asset.ASSET_LABEL,
            uid_alt=asset.SERIAL_NUMBER or asset.ASSET_TAG,
            model=(catalog.ARTICLE_MODEL or catalog.SMBIOS_NAME) if catalog else None,
            location=GeoLocation(city=city) if city else None,
            groups=([Group(uid=asset.DEPARTMENT_ID, name=asset.DEPARTMENT_PATH)] if asset.DEPARTMENT_PATH else None),
            created_time=first_seen,
            first_seen_time=first_seen,
            last_seen_time=EasyVistaDeviceAssetConnector._timestamp(asset.LAST_AUTOMATIC_DISCOVERY),
        )

        enrichments = None
        if email or fqdn:
            data = DeviceDataObject(Users=[email] if email else None, Full_qualified_domain_name=fqdn)
            enrichments = [DeviceEnrichmentObject(name="compliance", value="hygiene", data=data)]

        return DeviceOCSFModel(
            activity_id=2,
            activity_name="Collect",
            category_name="Discovery",
            category_uid=5,
            class_name="Device Inventory Info",
            class_uid=5001,
            type_name="Device Inventory Info: Collect",
            type_uid=500102,
            severity="Informational",
            severity_id=1,
            time=EasyVistaDeviceAssetConnector._timestamp(asset.LAST_UPDATE) or datetime.now(UTC).timestamp(),
            metadata=METADATA,
            device=device,
            enrichments=enrichments,
        )

    def _list_assets(self) -> Generator[EasyVistaAsset]:
        """
        Pages are linked by `@next` (EV Service Manager 2024.3+). Its URL drops the `fields` and `search`
        parameters, so only its `offset` is reused with the original parameters. Without `@next`, the next
        offset follows the records read, until `total_record_count` is reached (without it, until a short page).
        """
        params: dict[str, Any] = {"max_rows": PAGE_SIZE, "fields": ",".join(ASSET_FIELDS)}
        if self.configuration.search:
            params["search"] = self.configuration.search

        while True:
            payload = self.get("/assets", params=params)
            records = payload.get("records")
            if records is None and _as_int(payload.get("total_record_count")) == 0:
                records = []
            if not isinstance(records, list):
                self.error("EasyVista API returned a page of assets without a list of records on GET /assets")
            for record in records:
                try:
                    yield EasyVistaAsset.model_validate(record)
                except ValidationError as error:
                    self._skipped["invalid"] += 1
                    asset_id = record.get("ASSET_ID") if isinstance(record, dict) else None
                    self.log(
                        f"Skipping invalid EasyVista asset {asset_id}: {_validation_summary(error)}", level="warning"
                    )
            if not self.running:
                return

            if not records:
                break
            offset = _as_int(params.get("offset")) or 0
            next_link = parse_qs(urlsplit(payload.get("@next") or "").query).get("offset")
            if next_link:
                next_offset = _as_int(next_link[0])
                if next_offset is None or next_offset <= offset:
                    # Not a complete listing: the snapshot must not replace the cache
                    self.log(
                        f"EasyVista @next link does not move past offset {offset}: listing stopped", level="warning"
                    )
                    return
            else:
                total = _as_int(payload.get("total_record_count"))
                # Without a total, only a short page ends the listing
                last_page = len(records) < PAGE_SIZE if total is None else offset + len(records) >= total
                if last_page:
                    break
                next_offset = offset + len(records)
            params["offset"] = next_offset
        self._listing_complete = True

    def get_assets(self) -> Generator[DeviceOCSFModel]:
        """Yield the devices that are new or changed since the previous cycle."""
        with self.context as cache:
            known: dict[str, str] = cache.get(KNOWN_DEVICES_KEY, {})
        self._confirmed = {}
        self._in_flight = {}
        self._pushing = {}
        self._listing_complete = False
        self._cycle_failed = False
        self._changed = 0
        self._skipped.clear()
        listed = 0

        try:
            for asset in self._list_assets():
                if asset.is_removed:
                    self._skipped["removed"] += 1
                    continue
                try:
                    device = self.map_fields(asset)
                except ValidationError as error:
                    self._skipped["unmappable"] += 1
                    self.log(
                        f"Skipping EasyVista asset {asset.ASSET_ID}: {_validation_summary(error)}", level="warning"
                    )
                    continue
                if device is None:
                    self._skipped["no_hostname"] += 1
                    continue

                listed += 1
                # Without LAST_UPDATE, `time` falls back to now: excluded so an unchanged device keeps its fingerprint
                exclude = {"time"} if asset.LAST_UPDATE is None else None
                fingerprint = hashlib.sha256(device.model_dump_json(exclude=exclude).encode()).hexdigest()[:16]
                if known.get(asset.ASSET_ID) == fingerprint:
                    self._confirmed[asset.ASSET_ID] = fingerprint
                    continue
                self._in_flight[asset.ASSET_ID] = fingerprint
                self._changed += 1
                yield device
        except Exception:
            # Raised to asset_fetch_cycle, which backs off: the devices not pushed yet are left to the next cycle
            self._cycle_failed = True
            raise
        finally:
            self.log(
                f"{self._changed} new or changed devices out of {listed} listed, skipped: "
                f"{self._skipped['removed']} removed, {self._skipped['no_hostname']} without network identifier, "
                f"{self._skipped['invalid']} invalid, {self._skipped['unmappable']} unmappable",
                level="info",
            )

        # Without a trailing batch to push, no push saves the snapshot of the listing: save it here
        if self._listing_complete and not self._in_flight:
            self.update_checkpoint()

    @cached_property
    def _http_session(self) -> requests.Session:
        """The SDK session, with a hook recording the HTTP status of each Sekoia.io push."""
        session = AssetConnector._http_session.func(self)  # type: ignore[attr-defined]
        session.hooks["response"].append(self._record_push_status)
        return session

    def _record_push_status(self, response: requests.Response, *args: Any, **kwargs: Any) -> None:
        if response.request.method == "POST":
            self._last_push_status = response.status_code

    def post_assets_to_api(self, assets: AssetList, asset_connector_api_url: str) -> dict[str, str] | None:
        """
        Push a batch with the SDK. Its fingerprints are saved only when the push succeeds, so that:
        - a refused batch (HTTP 400, 413, 422) is pushed again one device at a time, and a device refused on
          its own is dropped and logged: it is sent again only once it changes;
        - any other failure (5xx, timeout, rate limit) leaves the devices of the batch to the next cycle.
        """
        uids = [item.device.uid for item in assets.items]  # type: ignore[union-attr]
        self._pushing = {uid: self._in_flight.pop(uid) for uid in uids if uid in self._in_flight}
        self._last_push_status = None
        try:
            response = super().post_assets_to_api(assets, asset_connector_api_url)
        except AssetConnectorRateLimitError:
            # The SDK pauses the connector for the delay given by Sekoia.io
            self._pushing = {}
            raise
        except Exception:
            self._pushing = {}
            self._cycle_failed = True
            raise
        batch, self._pushing = self._pushing, {}
        if response is not None:
            return response

        status = self._last_push_status
        if status not in self.REFUSED_PUSH_STATUSES:
            self._cycle_failed = True
            return None

        if len(assets.items) > 1:
            self.log(f"Sekoia.io refused a batch of devices (HTTP {status}): pushing them one by one", level="warning")
            self._in_flight.update(batch)
            for item in assets.items:
                self.push_assets_to_sekoia(AssetList(version=assets.version, items=[item]))
            return {}

        self.log(
            f"EasyVista device {uids[0]} refused by Sekoia.io (HTTP {status}): dropped until it changes", level="error"
        )
        self._pushing = batch
        self.update_checkpoint()
        return {}

    def update_checkpoint(self) -> None:
        """Confirm the batch just pushed and save the fingerprints of the devices listed so far."""
        self._confirmed.update(self._pushing)
        self._pushing = {}
        with self.context as cache:
            # Once every asset was listed, the snapshot replaces the cache and drops deleted devices
            known = {} if self._listing_complete else cache.get(KNOWN_DEVICES_KEY, {})
            cache[KNOWN_DEVICES_KEY] = {**known, **self._confirmed}

    def reset_checkpoint(self) -> None:
        """Forget every fingerprint so the next cycle pushes all devices."""
        with self.context as cache:
            cache.pop(KNOWN_DEVICES_KEY, None)
        self._confirmed = {}
        self.log("EasyVista device checkpoint reset: every device is pushed again", level="info")

    def asset_fetch_cycle(self) -> None:
        """
        The SDK waits for the next cycle only after a cycle that yielded nothing. After a cycle that pushed
        devices, wait out the rest of the frequency instead of listing the whole inventory again at once.
        After a failed cycle, wait with an exponential backoff capped to the frequency. The waits end as soon
        as the connector is stopped.
        """
        started = time.monotonic()
        try:
            super().asset_fetch_cycle()
        except AssetConnectorRateLimitError:
            # The SDK waits for the delay given by the rate limit
            raise
        except Exception:
            self._cycle_failed = True
            self._wait_after_cycle(started, sdk_waited=False)
            raise
        self._wait_after_cycle(started, sdk_waited=self._changed == 0)

    def _wait_after_cycle(self, started: float, sdk_waited: bool) -> None:
        if sdk_waited:
            # A cycle that yielded nothing and did not raise: it succeeded, and the SDK already waited
            self._consecutive_failures = 0
            return

        if self._cycle_failed:
            wait = min(self.frequency, self.ERROR_BACKOFF * 2**self._consecutive_failures)
            self._consecutive_failures += 1
            self.log(
                f"EasyVista device collection failed ({self._consecutive_failures} in a row): "
                f"next attempt in {wait} seconds",
                level="warning",
            )
        else:
            self._consecutive_failures = 0
            wait = round(self.frequency - (time.monotonic() - started))
            if wait <= 0:
                return
            self.log(f"Next EasyVista device collection in {wait} seconds", level="info")
        self._stop_event.wait(wait)

    def get_mapped_fields(self) -> dict[str, str]:
        """Return the EasyVista -> OCSF field mapping, mirroring device_mapping.yml (one target per source)."""
        return {
            "ASSET_ID": "device.uid",
            "NETWORK_IDENTIFIER": "device.hostname",
            "ASSET_LABEL": "device.desc",
            "SERIAL_NUMBER": "device.uid_alt",
            "ASSET_TAG": "device.uid_alt",
            "SERVER_TYPE_ID": "device.type_id",
            "CATALOG_ASSET.ARTICLE_MODEL": "device.model",
            "CATALOG_ASSET.SMBIOS_NAME": "device.model",
            "LOCATION.CITY": "device.location.city",
            "DEPARTMENT_ID": "device.groups.uid",
            "DEPARTMENT_PATH": "device.groups.name",
            "INSTALLATION_DATE": "device.created_time",
            "ENTRY_DATE": "device.created_time",
            "LAST_AUTOMATIC_DISCOVERY": "device.last_seen_time",
            "LAST_UPDATE": "time",
            "EMPLOYEE.E_MAIL": "enrichments.data.Users",
        }
