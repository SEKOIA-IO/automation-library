from collections.abc import Generator
from datetime import datetime, timedelta
from functools import cached_property
from urllib.parse import urljoin

from dateutil.parser import isoparse
from pydantic import ValidationError
from requests.exceptions import RequestException
from sekoia_automation.asset_connector import AssetConnector
from sekoia_automation.asset_connector.models.connector import AssetList
from sekoia_automation.asset_connector.models.ocsf.base import Metadata, Product
from sekoia_automation.asset_connector.models.ocsf.device import (
    Device,
    DeviceDataObject,
    DeviceEnrichmentObject,
    DeviceHardwareInfo,
    DeviceOCSFModel,
    DeviceTypeId,
    DeviceTypeStr,
    EncryptionObject,
    NetworkInterface,
    NetworkInterfaceTypeId,
    NetworkInterfaceTypeStr,
    OperatingSystem,
    OSTypeId,
    OSTypeStr,
)
from sekoia_automation.storage import PersistentJSON

from harfanglab.asset_connector.models import HarfanglabAgent
from harfanglab.client import ApiClient
from harfanglab.helpers import handle_uri


class HarfanglabAssetConnector(AssetConnector):
    # Configuration Constants
    AGENT_ENDPOINT: str = "/api/data/endpoint/Agent"
    DEVICE_ORDERING_FIELD: str = "firstseen"

    # Renamed when the serial number was added, so the agents seen before are fetched again once
    CHECKPOINT_KEY: str = "most_recent_date_seen_v2"
    LEGACY_CHECKPOINT_KEY: str = "most_recent_date_seen"

    # Values firmware puts in place of a serial number it does not know
    PLACEHOLDER_SERIAL_NUMBERS = frozenset(
        {
            "default string",
            "n/a",
            "none",
            "not applicable",
            "not specified",
            "null",
            "system serial number",
            "to be filled by o.e.m.",
            "unknown",
        }
    )
    PRODUCT_NAME: str = "Harfanglab EDR"
    PRODUCT_VERSION: str = "24.12"
    METADATA_VERSION: str = "1.5.0"
    DEFAULT_LIMIT: int = 1000

    # OCSF Constants
    ACTIVITY_ID: int = 2
    ACTIVITY_NAME: str = "Collect"
    CATEGORY_NAME: str = "Discovery"
    CATEGORY_UID: int = 5
    CLASS_NAME: str = "Device Inventory Info"
    CLASS_UID: int = 5001
    TYPE_NAME: str = "Device Inventory Info: Collect"
    TYPE_UID: int = 500102

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.context = PersistentJSON("context.json", self._data_path)
        self._latest_time: str | None = None
        self._batches_posted = 0
        self._batches_accepted = 0
        self._cycle_running = False

    @property
    def most_recent_date_seen(self) -> str | None:
        with self.context as cache:
            return cache.get(self.CHECKPOINT_KEY)

    @cached_property
    def base_url(self) -> str:
        return handle_uri(self.module.configuration["url"])

    @cached_property
    def client(self) -> ApiClient:
        return ApiClient(token=self.module.configuration["api_token"], instance_url=self.base_url)

    @staticmethod
    def extract_timestamp(agent: HarfanglabAgent) -> datetime:
        """
        Extract and parse the 'firstseen' timestamp from the agent.
        Args:
            agent (HarfanglabAgent): Harfanglab agent data.
        Returns:
            datetime: Parsed 'firstseen' timestamp.
        """
        return isoparse(agent.firstseen)

    @staticmethod
    def extract_os_type(os_type: str | None) -> str:
        """
        Normalize and validate OS type string.
        Args:
            os_type (str | None): OS type string from Harfanglab asset.
        Returns:
            str: Normalized OS type or "OTHER"/"UNKNOWN".
        """
        if not os_type:
            return "UNKNOWN"

        normalized_os = os_type.strip().upper()
        valid_types = {member.name for member in OSTypeStr}

        if normalized_os not in valid_types:
            return "OTHER"

        return normalized_os

    @cached_property
    def metadata(self) -> Metadata:
        """
        Build Metadata object for OCSF assets.
        Returns:
            Metadata: OCSF Metadata object.
        """
        return Metadata(
            product=Product(name=self.PRODUCT_NAME, version=self.PRODUCT_VERSION), version=self.METADATA_VERSION
        )

    def build_operating_system(self, os_product_type: str | None, os_type: str | None) -> OperatingSystem:
        """
        Build OperatingSystem object from Harfanglab asset data.
        Args:
            os_product_type (str | None): OS product type from Harfanglab asset.
            os_type (str | None): OS type from Harfanglab asset.
        Returns:
            OperatingSystem: Mapped OCSF OperatingSystem object.
        """
        os_type = self.extract_os_type(os_type)
        return OperatingSystem(name=os_product_type, type=OSTypeStr[os_type], type_id=OSTypeId[os_type])

    def _detect_network_interface_type(
        self, agent: HarfanglabAgent
    ) -> tuple[NetworkInterfaceTypeStr, NetworkInterfaceTypeId]:
        """
        Detect network interface type based on agent data.
        Args:
            agent (HarfanglabAgent): Harfanglab agent data.
        Returns:
            tuple: (NetworkInterfaceTypeStr, NetworkInterfaceTypeId)
        """
        subnet_info = agent.subnet
        interface_name = (subnet_info.name or "").lower() if subnet_info else ""

        # Detect wireless interfaces
        wireless_indicators = ("wifi", "wlan", "wireless", "wi-fi", "80211")
        if any(indicator in interface_name for indicator in wireless_indicators):
            return NetworkInterfaceTypeStr.WIRELESS, NetworkInterfaceTypeId.WIRELESS

        # Detect mobile/cellular interfaces
        mobile_indicators = ("mobile", "cellular", "lte", "5g", "4g", "3g", "wwan")
        if any(indicator in interface_name for indicator in mobile_indicators):
            return NetworkInterfaceTypeStr.MOBILE, NetworkInterfaceTypeId.MOBILE

        # Detect tunnel/VPN interfaces
        tunnel_indicators = ("tun", "tap", "vpn", "tunnel")
        if any(indicator in interface_name for indicator in tunnel_indicators):
            return NetworkInterfaceTypeStr.TUNNEL, NetworkInterfaceTypeId.TUNNEL

        # Default to wired
        return NetworkInterfaceTypeStr.WIRED, NetworkInterfaceTypeId.WIRED

    def build_network_interface(self, agent: HarfanglabAgent) -> NetworkInterface | None:
        """
        Build NetworkInterface object from Harfanglab agent data.
        Args:
            agent (HarfanglabAgent): Harfanglab agent data.
        Returns:
            NetworkInterface | None: Mapped OCSF NetworkInterface object or None if no data
        """
        ip = agent.ipaddress
        subnet_info = agent.subnet

        if not ip and not subnet_info:
            return None

        # Determine interface type based on available data
        interface_type, interface_type_id = self._detect_network_interface_type(agent)

        return NetworkInterface(
            hostname=agent.hostname,
            ip=ip,
            name=subnet_info.name if subnet_info else None,
            type=interface_type,
            type_id=interface_type_id,
            uid=subnet_info.id if subnet_info else None,
        )

    def build_device(self, agent: HarfanglabAgent) -> Device:
        """
        Build Device object from Harfanglab agent data.
        Args:
            agent (HarfanglabAgent): Harfanglab agent data.
        Returns:
            Device: Mapped OCSF Device object.
        """
        first_seen_time = None
        last_seen_time = None
        boot_time = None
        created_time = None

        try:
            if agent.firstseen:
                first_seen_time = isoparse(agent.firstseen).timestamp()
            if agent.lastseen:
                last_seen_time = isoparse(agent.lastseen).timestamp()
            if agent.machine_boottime:
                boot_time = int(isoparse(agent.machine_boottime).timestamp())
            if agent.installdate:
                created_time = datetime.fromisoformat(agent.installdate).timestamp()
        except (ValueError, TypeError) as e:
            self.log(f"Error parsing timestamps for asset {agent.id}: {e}", level="warning")

        network_interface = self.build_network_interface(agent)

        return Device(
            type_id=DeviceTypeId.DESKTOP,
            type=DeviceTypeStr.DESKTOP,
            uid=agent.id,
            os=self.build_operating_system(agent.osproducttype, agent.ostype),
            hostname=agent.hostname,
            domain=agent.domainname,
            ip=agent.ipaddress,
            subnet=agent.ipmask,
            network_interfaces=[network_interface] if network_interface else None,
            first_seen_time=first_seen_time,
            last_seen_time=last_seen_time,
            boot_time=boot_time,
            created_time=created_time,
            desc=agent.description,
            is_managed=agent.policy is not None,
            is_trusted=agent.has_valid_password,
            hypervisor=None,
            region=None,
            model=agent.producttype,
            hw_info=self.build_hardware_info(agent),
        )

    @classmethod
    def build_hardware_info(cls, agent: HarfanglabAgent) -> DeviceHardwareInfo | None:
        """Return the serial number of the machine, None when it is empty or a placeholder."""
        serial_number = (agent.machine_serial or "").strip()
        if len(set(serial_number)) <= 1 or serial_number.lower() in cls.PLACEHOLDER_SERIAL_NUMBERS:
            return None
        return DeviceHardwareInfo(serial_number=serial_number)

    def build_enrichments(self, agent: HarfanglabAgent) -> DeviceEnrichmentObject | None:
        """
        Build enrichment object for device compliance hygiene data.
        Args:
            agent (HarfanglabAgent): Harfanglab agent data.
        Returns:
            DeviceEnrichmentObject | None: Enrichment object or None if no data.
        """
        policy = agent.policy

        # Extract firewall status
        firewall_enabled = policy.windows_self_protection_feature_firewall if policy else None
        firewall_status = "Enabled" if firewall_enabled else "Disabled" if firewall_enabled is not None else None

        # Extract encryption info
        encrypted_count = agent.encrypted_disk_count or 0
        total_count = agent.disk_count or 0

        encryption_obj = None
        if total_count > 0:
            encryption_obj = EncryptionObject(
                partitions={f"disk_{i}": "Enabled" if i < encrypted_count else "Disabled" for i in range(total_count)}
            )

        fqdn = f"{agent.hostname}.{agent.dnsdomainname}" if agent.dnsdomainname else None

        if not firewall_status and not encryption_obj and not fqdn:
            return None

        device_data_object = DeviceDataObject(
            Firewall_status=firewall_status,
            Storage_encryption=encryption_obj,
            Users=None,
            Full_qualified_domain_name=fqdn,
        )

        enrichment_object = DeviceEnrichmentObject(name="compliance", value="hygiene", data=device_data_object)

        return enrichment_object

    def map_fields(self, agent: HarfanglabAgent) -> DeviceOCSFModel:
        """
        Map Harfanglab agent fields to OCSF Device model.
        Args:
            agent (HarfanglabAgent): Harfanglab agent data.
        Returns:
            DeviceOCSFModel: Mapped OCSF device model.
        """
        try:
            self.log(f"Mapping asset - ID: {agent.id}, Hostname: {agent.hostname}", level="debug")

            enrichments = self.build_enrichments(agent)

            return DeviceOCSFModel(
                activity_id=self.ACTIVITY_ID,
                activity_name=self.ACTIVITY_NAME,
                category_name=self.CATEGORY_NAME,
                category_uid=self.CATEGORY_UID,
                class_name=self.CLASS_NAME,
                class_uid=self.CLASS_UID,
                type_name=self.TYPE_NAME,
                type_uid=self.TYPE_UID,
                time=self.extract_timestamp(agent).timestamp(),
                metadata=self.metadata,
                device=self.build_device(agent),
                enrichments=[enrichments] if enrichments else None,
            )
        except (KeyError, ValueError) as e:
            self.log(f"Failed to map asset - ID: {agent.id}, Error: {e!s}", level="error")
            raise

    def _fetch_devices(self, from_date: str | None) -> Generator[list[HarfanglabAgent]]:
        """
        Fetch devices from Harfanglab API with pagination.
        Args:
            from_date (str | None): ISO 8601 formatted date string to filter devices first seen after this date.
        Yields:
            Generator[list[HarfanglabAgent]]: Generator yielding lists of parsed agent objects.
        """
        self.log(f"Fetching devices from Harfanglab API - Start date: {from_date or 'beginning'}", level="info")

        current_url = urljoin(self.base_url, self.AGENT_ENDPOINT)
        params: dict[str, str | int] = {
            "ordering": self.DEVICE_ORDERING_FIELD,
            "limit": self.DEFAULT_LIMIT,
        }

        if from_date:
            params["firstseen"] = from_date

        try:
            device_response = self.client.get(current_url, params=params)
            device_response.raise_for_status()

            page_number = 1

            while self.running:
                raw_page = device_response.json()
                count = raw_page.get("count", 0)
                results_count = len(raw_page.get("results", []))

                self.log(
                    f"Retrieved page {page_number} - Total count: {count}, Results in page: {results_count}",
                    level="info",
                )

                if not raw_page or count == 0:
                    self.log("No more devices to fetch", level="info")
                    return

                agents: list[HarfanglabAgent] = []
                for item in raw_page.get("results", []):
                    try:
                        agents.append(HarfanglabAgent.model_validate(item))
                    except ValidationError as e:
                        self.log(
                            f"Skipping device (ID: {item.get('id', 'unknown')}) due to validation error: {e}",
                            level="warning",
                        )

                yield agents

                next_page = raw_page.get("next")
                if not next_page:
                    self.log(f"Pagination complete - Total pages processed: {page_number}", level="info")
                    return

                page_number += 1
                current_url = urljoin(self.base_url, next_page)

                self.log(f"Fetching next page {page_number} - URL: {current_url}", level="debug")

                device_response = self.client.get(current_url)
                device_response.raise_for_status()

        except RequestException as e:
            self.log(f"API request failed - URL: {current_url}, Error: {e!s}", level="error")
            raise

    def iterate_devices(self) -> Generator[list[HarfanglabAgent]]:
        """
        Iterate over devices fetched from the Harfanglab API, updating the checkpoint timestamp as needed.
        Yields:
            Generator[list[HarfanglabAgent]]: Generator yielding lists of agent objects.
        """
        orig_date = isoparse(self.most_recent_date_seen) if self.most_recent_date_seen else None
        max_date: datetime | None = None

        self.log(f"Starting device iteration - Checkpoint date: {self.most_recent_date_seen or 'None'}", level="info")

        device_count = 0

        try:
            for agents in self._fetch_devices(from_date=self.most_recent_date_seen):
                if not agents:
                    continue

                device_count += len(agents)

                last_agent = max(agents, key=self.extract_timestamp)
                last_ts = self.extract_timestamp(last_agent)
                candidate = last_ts + timedelta(microseconds=1)

                if max_date is None or candidate > max_date:
                    max_date = candidate

                yield agents

            self.log(f"Device iteration complete - Total devices processed: {device_count}", level="info")

            if max_date and (orig_date is None or max_date > orig_date):
                self.log(
                    f"Updating checkpoint - New date: {max_date.isoformat()}, "
                    f"Previous date: {orig_date.isoformat() if orig_date else 'None'}",
                    level="info",
                )
                self._latest_time = max_date.isoformat()

        except Exception as e:
            self.log(f"Device iteration failed - Error: {e!s}, Devices processed: {device_count}", level="error")
            raise

    def asset_fetch_cycle(self) -> None:
        """Run a cycle and move the checkpoint only once every batch is accepted.

        The SDK updates the checkpoint after each accepted batch and goes on after a refused one, so the
        agents of a refused batch would never be fetched again.
        """
        self._batches_posted = self._batches_accepted = 0
        self._cycle_running = True
        try:
            super().asset_fetch_cycle()
        finally:
            self._cycle_running = False

        if self._batches_accepted < self._batches_posted:
            self.log(
                f"{self._batches_posted - self._batches_accepted} of {self._batches_posted} batches were not "
                "accepted, the checkpoint is kept and the next cycle sends everything again",
                level="warning",
            )
            self._stop_event.wait(self.frequency)
        elif self._batches_posted:
            self.update_checkpoint()

    def post_assets_to_api(self, assets: AssetList, asset_connector_api_url: str) -> dict[str, str] | None:
        """Count the batches posted, to compare them with the accepted ones at the end of the cycle."""
        self._batches_posted += 1
        response: dict[str, str] | None = super().post_assets_to_api(assets, asset_connector_api_url)
        return response

    def update_checkpoint(self) -> None:
        """Store the latest date seen. During a cycle, only count the accepted batch."""
        if self._cycle_running:
            self._batches_accepted += 1
            return

        if self._latest_time:
            with self.context as cache:
                cache[self.CHECKPOINT_KEY] = self._latest_time

            self.log(f"Checkpoint updated successfully - New timestamp: {self._latest_time}", level="debug")
        else:
            self.log("No checkpoint update needed - No new timestamp available", level="debug")

    def reset_checkpoint(self) -> None:
        """Clear the checkpoint so all devices are re-fetched from scratch."""
        with self.context as cache:
            cache.pop(self.CHECKPOINT_KEY, None)
            cache.pop(self.LEGACY_CHECKPOINT_KEY, None)
        self._latest_time = None
        self.log("Checkpoint reset: all devices will be re-fetched", level="info")

    def get_mapped_fields(self) -> dict[str, str]:
        """Return the HarfangLab -> OCSF field mapping of device_mapping.yml, static values left out.

        A change of this mapping makes the SDK fetch every agent again.
        """
        return {
            "firstseen": "time, device.first_seen_time",
            "id": "device.uid",
            "osproducttype": "device.os.name",
            "ostype": "device.os.type, device.os.type_id",
            "hostname": "device.hostname, device.network_interfaces[0].hostname",
            "domainname": "device.domain",
            "ipaddress": "device.network_interfaces[0].ip",
            "ipmask": "device.subnet",
            "subnet.name": "device.network_interfaces[0].name",
            "subnet.id": "device.network_interfaces[0].uid",
            "calculated: subnet": "device.network_interfaces[0].type, device.network_interfaces[0].type_id",
            "lastseen": "device.last_seen_time",
            "machine_boottime": "device.boot_time",
            "installdate": "device.created_time",
            "description": "device.desc",
            "policy": "device.is_managed",
            "has_valid_password": "device.is_trusted",
            "producttype": "device.model",
            "machine_serial": "device.hw_info.serial_number",
            "policy.windows_self_protection_feature_firewall": "enrichments[0].data.Firewall_status",
            "encrypted_disk_count && disk_count": "enrichments[0].data.Storage_encryption.partitions",
        }

    def get_assets(self) -> Generator[DeviceOCSFModel]:
        self.log(f"Asset generation started - Data path: {self._data_path.absolute()}", level="info")

        assets_generated = 0
        assets_skipped = 0

        try:
            for agents in self.iterate_devices():
                for agent in agents:
                    try:
                        yield self.map_fields(agent)
                        assets_generated += 1
                    except (KeyError, ValueError) as e:
                        assets_skipped += 1
                        self.log(
                            f"Asset skipped - ID: {agent.id}, Hostname: {agent.hostname}, Reason: {e!s}",
                            level="warning",
                        )
                        continue

            self.log(
                f"Asset generation completed - Total generated: {assets_generated}, Skipped: {assets_skipped}",
                level="info",
            )

        except Exception as e:
            self.log(
                f"Asset generation failed - Generated: {assets_generated}, Skipped: {assets_skipped}, Error: {e!s}",
                level="error",
            )
            raise
