"""SentinelOne Device Asset Connector module.

This module provides functionality to collect device assets from SentinelOne
and format them according to OCSF standards.
"""

from collections.abc import Generator
from functools import cached_property
from typing import Any

from dateutil.parser import isoparse
from sekoia_automation.asset_connector import AssetConnector
from sekoia_automation.asset_connector.models.connector import AssetList
from sekoia_automation.asset_connector.models.ocsf.base import (
    Metadata,
    Product,
)
from sekoia_automation.asset_connector.models.ocsf.device import (
    Device,
    DeviceDataObject,
    DeviceEnrichmentObject,
    DeviceHardwareInfo,
    DeviceOCSFModel,
    DeviceTypeId,
    DeviceTypeStr,
    GeoLocation,
    Group,
    NetworkInterface,
    OperatingSystem,
    Organization,
    OSTypeId,
    OSTypeStr,
    RiskLevelId,
    RiskLevelStr,
)
from sekoia_automation.storage import PersistentJSON

from sentinelone_module.asset_connector.models import SentinelOneAgent
from sentinelone_module.base import SentinelOneModule
from sentinelone_module.client import SentinelOneClient


class SentinelOneDeviceAssetConnector(AssetConnector):
    """Asset connector for collecting device data from SentinelOne.

    This connector fetches agent/device information from SentinelOne and formats it
    according to OCSF (Open Cybersecurity Schema Framework) standards.
    """

    module: SentinelOneModule

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Initialize the SentinelOne Device Asset Connector.

        Args:
            *args: Variable length argument list.
            **kwargs: Arbitrary keyword arguments.
        """
        super().__init__(*args, **kwargs)
        self.context = PersistentJSON("context.json", self._data_path)
        self.new_most_recent_date: str | None = None
        self._batches_posted = 0
        self._batches_accepted = 0
        self._cycle_running = False

    @cached_property
    def client(self) -> SentinelOneClient:
        """Get the SentinelOne HTTP client instance.

        Returns:
            Configured SentinelOneClient instance.
        """
        configuration = self.module.configuration
        return SentinelOneClient(
            hostname=configuration.hostname,
            api_token=configuration.api_token,
            rate_limit_per_second=20,  # Limit to 25 requests per second in the documentation so we set 20 to be safe
        )

    # Renamed when the serial number was added, so the agents seen before are fetched again once
    CHECKPOINT_KEY = "most_recent_date_seen_v2"
    LEGACY_CHECKPOINT_KEY = "most_recent_date_seen"

    # Values firmware and products put in place of a serial number they do not know
    PLACEHOLDER_IDENTIFIERS = frozenset(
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

    @property
    def most_recent_date_seen(self) -> str | None:
        """Get the most recent date seen from the context cache.

        Returns:
            The most recent date seen as a string, or None if not set.
        """
        with self.context as cache:
            result: str | None = cache.get(self.CHECKPOINT_KEY, None)
            return result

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
        """Update the checkpoint with the most recent date seen. During a cycle, only count the accepted batch.

        Raises:
            ValueError: If new_most_recent_date is None.
        """
        if self._cycle_running:
            self._batches_accepted += 1
            return

        if self.new_most_recent_date is None:
            self.log("Warning: new_most_recent_date is None, skipping checkpoint update", level="warning")
            return

        try:
            with self.context as cache:
                cache[self.CHECKPOINT_KEY] = self.new_most_recent_date
                self.log(f"Checkpoint updated with date: {self.new_most_recent_date}", level="info")
        except Exception as e:
            self.log(f"Failed to update checkpoint: {e!s}", level="error")

    def reset_checkpoint(self) -> None:
        """Clear the checkpoint so all devices are re-fetched from scratch."""
        with self.context as cache:
            cache.pop(self.CHECKPOINT_KEY, None)
            cache.pop(self.LEGACY_CHECKPOINT_KEY, None)
        self.new_most_recent_date = None
        self.log("Checkpoint reset: all devices will be re-fetched", level="info")

    def get_mapped_fields(self) -> dict[str, str]:
        """Return the SentinelOne -> OCSF field mapping of device_mapping.yml, static values left out.

        A change of this mapping makes the SDK fetch every agent again.
        """
        return {
            "createdAt": "time, device.created_time",
            "agentVersion": "metadata.product.version",
            "uuid || id": "device.uid",
            "id": "device.uid_alt",
            "externalId": "device.eid",
            "computerName": "device.hostname, device.name",
            "domain": "device.domain, enrichments[0].value, enrichments[0].data.Full_qualified_domain_name",
            "machineType": "device.type, device.type_id",
            "osName + ' ' + osRevision": "device.os.name",
            "osType": "device.os.type, device.os.type_id",
            "externalIp": "device.ip",
            "groupIp": "device.subnet",
            "networkInterfaces": "device.network_interfaces",
            "modelName": "device.model",
            "serialNumber": "device.hw_info.serial_number",
            "registeredAt": "device.first_seen_time",
            "lastActiveDate": "device.last_seen_time",
            "osStartTime": "device.boot_time",
            "isUpToDate": "device.is_compliant, enrichments[0].value",
            "siteName": "device.region",
            "groupName": "device.groups[].name",
            "groupId || groupName": "device.groups[].uid",
            "locations[0].name": "device.location.city",
            "accountName / accountId": "device.org",
            "infected + activeThreats": "device.risk_level / device.risk_level_id",
            "activeThreats": "device.risk_score, enrichments[0].value",
            "firewallEnabled": "enrichments[0].value, enrichments[0].data.Firewall_status",
            "lastLoggedInUserName + osUsername": "enrichments[0].value, enrichments[0].data.Users",
            "infected": "enrichments[0].value",
        }

    @classmethod
    def get_hardware_info(cls, agent: SentinelOneAgent) -> DeviceHardwareInfo | None:
        """Return the hardware information of the agent: its serial number, None when empty or a placeholder."""
        serial_number = (agent.serialNumber or "").strip()
        if len(set(serial_number)) <= 1 or serial_number.lower() in cls.PLACEHOLDER_IDENTIFIERS:
            return None
        return DeviceHardwareInfo(serial_number=serial_number)

    def get_last_created_date(self, agents: list[SentinelOneAgent]) -> str:
        """Get the last created date from the list of agents.

        Args:
            agents: List of SentinelOne agents.

        Returns:
            The last created date as a string.

        Raises:
            ValueError: If the agents list is empty.
        """
        if not agents:
            raise ValueError("Cannot get last created date from empty agents list")
        return max(agent.createdAt for agent in agents)

    def fetch_agents(self, cursor: str | None = None) -> tuple[list[SentinelOneAgent], str | None]:
        """Fetch agents from SentinelOne.

        Args:
            cursor: Optional cursor for pagination.

        Returns:
            Tuple of (agents list, next cursor).

        Raises:
            Exception: If the page cannot be fetched.
        """
        try:
            # Build query parameters
            params: dict[str, Any] = {"limit": 100}

            if self.most_recent_date_seen:
                params["createdAt__gt"] = self.most_recent_date_seen

            if cursor:
                params["cursor"] = cursor

            # Make API request
            response = self.client.get("/web/api/v2.1/agents", params=params)

            # Check for errors in response
            if response.get("errors"):
                self.log(f"Errors in API response: {response['errors']}", level="error")

            # Extract agents data
            agents_data = response.get("data", [])
            if not agents_data:
                if response.get("errors"):
                    raise RuntimeError("SentinelOne returned errors and no agent")
                self.log("No agents found in response", level="info")
                return [], None

            agents = [SentinelOneAgent(**agent) for agent in agents_data]

            # Update checkpoint with the most recent date
            if agents:
                self.new_most_recent_date = self.get_last_created_date(agents)

            # Get next cursor from pagination
            next_cursor = None
            pagination = response.get("pagination")
            if pagination:
                next_cursor = pagination.get("nextCursor")

            return agents, next_cursor

        except Exception as e:
            self.log(f"Exception while fetching agents: {e}", level="error")
            raise

    def list_all_agents(self) -> list[SentinelOneAgent]:
        """Fetch all agents from SentinelOne using pagination.

        Returns:
            List of all agents from SentinelOne, empty when a page cannot be fetched: the checkpoint
            does not move, so the next cycle fetches everything again.
        """
        all_agents: list[SentinelOneAgent] = []
        cursor = None

        while True:
            try:
                agents, next_cursor = self.fetch_agents(cursor)
            except Exception:
                self.log("Agent collection incomplete, the checkpoint is kept for the next cycle", level="warning")
                self.new_most_recent_date = None
                return []

            all_agents.extend(agents)

            if not next_cursor:
                break

            cursor = next_cursor
            self.log(f"Fetched {len(all_agents)} agents so far, continuing with next page", level="info")

        return all_agents

    def get_device_os(self, os_type: str | None, os_name: str | None, os_revision: str | None) -> OperatingSystem:
        """Get operating system information for a device.

        Args:
            os_type: The OS type (linux, windows, macos, etc.).
            os_name: The OS name (e.g., "Windows 10", "Ubuntu").
            os_revision: The OS revision/version.

        Returns:
            OperatingSystem object with mapped OS information.
        """
        # Determine OS name for display (include version if available)
        if os_name and os_revision:
            display_name = f"{os_name} {os_revision}"
        elif os_name:
            display_name = os_name
        elif os_type:
            display_name = os_type
        else:
            display_name = "Unknown"

        # Map OS type to OCSF types
        if not os_type:
            return OperatingSystem(name=display_name, type=OSTypeStr.OTHER, type_id=OSTypeId.OTHER)

        match os_type.lower():
            case "windows":
                return OperatingSystem(name=display_name, type=OSTypeStr.WINDOWS, type_id=OSTypeId.WINDOWS)
            case "macos":
                return OperatingSystem(name=display_name, type=OSTypeStr.MACOS, type_id=OSTypeId.MACOS)
            case "linux":
                return OperatingSystem(name=display_name, type=OSTypeStr.LINUX, type_id=OSTypeId.LINUX)
            case "ios":
                return OperatingSystem(name=display_name, type=OSTypeStr.IOS, type_id=OSTypeId.IOS)
            case "android":
                return OperatingSystem(name=display_name, type=OSTypeStr.ANDROID, type_id=OSTypeId.ANDROID)
            case _:
                return OperatingSystem(name=display_name, type=OSTypeStr.OTHER, type_id=OSTypeId.OTHER)

    def get_device_type(self, machine_type: str | None) -> tuple[DeviceTypeStr, DeviceTypeId]:
        """Map SentinelOne machine type to OCSF device type.

        Args:
            machine_type: The machine type from SentinelOne.

        Returns:
            Tuple of (DeviceTypeStr, DeviceTypeId).
        """
        if not machine_type:
            return DeviceTypeStr.OTHER, DeviceTypeId.OTHER

        match machine_type.lower():
            case "desktop":
                return DeviceTypeStr.DESKTOP, DeviceTypeId.DESKTOP
            case "laptop":
                return DeviceTypeStr.DESKTOP, DeviceTypeId.DESKTOP
            case "server":
                return DeviceTypeStr.SERVER, DeviceTypeId.SERVER
            case "tablet":
                return DeviceTypeStr.MOBILE, DeviceTypeId.MOBILE
            case "mobile":
                return DeviceTypeStr.MOBILE, DeviceTypeId.MOBILE
            case "virtual":
                return DeviceTypeStr.VIRTUAL, DeviceTypeId.VIRTUAL
            case _:
                return DeviceTypeStr.OTHER, DeviceTypeId.OTHER

    def map_fields(self, agent: SentinelOneAgent) -> DeviceOCSFModel:
        """Map SentinelOne agent data to OCSF format.

        Args:
            agent: SentinelOneAgent object containing device data.

        Returns:
            DeviceOCSFModel instance with mapped device data.

        Raises:
            ValueError: If required device data is missing.
        """
        # Validate required fields
        if not agent.id:
            raise ValueError("Agent ID is required")
        if not agent.computerName:
            raise ValueError("Computer name is required")

        # Determine device type
        device_type_str, device_type_id = self.get_device_type(agent.machineType)

        # Map network interfaces if available
        network_interfaces = None
        if agent.networkInterfaces:
            network_interfaces = []
            for iface in agent.networkInterfaces:
                # Get the first IP address from inet list
                ip_address = None
                if iface.inet and len(iface.inet) > 0:
                    ip_address = iface.inet[0]

                network_interfaces.append(
                    NetworkInterface(
                        name=iface.name,
                        mac=iface.physical,
                        ip=ip_address,
                        uid=iface.id,
                    )
                )

        # Parse timestamps
        timestamp = isoparse(agent.createdAt).timestamp()
        created_time = timestamp
        first_seen_time = isoparse(agent.registeredAt).timestamp() if agent.registeredAt else None
        last_seen_time = isoparse(agent.lastActiveDate).timestamp() if agent.lastActiveDate else None
        boot_time = isoparse(agent.osStartTime).timestamp() if agent.osStartTime else None

        # Build groups list if available
        groups = None
        if agent.groupName or agent.groupId:
            groups = [
                Group(
                    name=agent.groupName or "Unknown",
                    uid=agent.groupId or agent.groupName or "unknown",
                )
            ]

        # Build location from locations list if available
        location = None
        if agent.locations and len(agent.locations) > 0:
            # Use the first location's name as city
            location = GeoLocation(city=agent.locations[0].name)

        # Determine risk level from infection state and active threats
        if agent.infected:
            risk_level: RiskLevelStr | None = RiskLevelStr.CRITICAL
            risk_level_id: RiskLevelId | None = RiskLevelId.CRITICAL
        elif agent.activeThreats:
            risk_level = RiskLevelStr.HIGH
            risk_level_id = RiskLevelId.HIGH
        else:
            risk_level = RiskLevelStr.INFO
            risk_level_id = RiskLevelId.INFO

        # Build org from SentinelOne account
        org = None
        if agent.accountName or agent.accountId:
            org = Organization(name=agent.accountName or agent.accountId, uid=agent.accountId)

        # Create the device object with enhanced fields
        device = Device(
            hostname=agent.computerName,
            name=agent.computerName,
            uid=agent.uuid or agent.id,
            uid_alt=agent.id if agent.uuid else None,  # Use ID as alternate UID when UUID is primary
            eid=agent.externalId,
            type_id=device_type_id,
            type=device_type_str,
            os=self.get_device_os(agent.osType, agent.osName, agent.osRevision),
            location=location,
            domain=agent.domain,
            ip=agent.externalIp,
            subnet=agent.groupIp,  # Network subnet/range (e.g., "31.155.5.x")
            network_interfaces=network_interfaces,
            model=agent.modelName,
            hw_info=self.get_hardware_info(agent),
            boot_time=boot_time,
            created_time=created_time,
            first_seen_time=first_seen_time,
            last_seen_time=last_seen_time,
            is_managed=True,  # SentinelOne agents are managed by definition
            is_compliant=agent.isUpToDate if agent.isUpToDate is not None else None,
            region=agent.siteName,  # Using site name as region
            groups=groups,
            org=org,
            risk_level=risk_level,
            risk_level_id=risk_level_id,
            risk_score=agent.activeThreats,
        )

        # Build a single enrichment with all additional device information
        enrichment_parts: list[str] = []
        enrichment_data: dict[str, Any] = {}

        if agent.firewallEnabled is not None:
            firewall_status = "Enabled" if agent.firewallEnabled else "Disabled"
            enrichment_parts.append(f"Firewall: {firewall_status}")
            enrichment_data["Firewall_status"] = firewall_status

        if agent.domain:
            enrichment_parts.append(f"Domain: {agent.domain}")
            enrichment_data["Full_qualified_domain_name"] = agent.domain

        users = []
        if agent.lastLoggedInUserName:
            users.append(agent.lastLoggedInUserName)
        if agent.osUsername and agent.osUsername not in users:
            users.append(agent.osUsername)
        if users:
            enrichment_parts.append(f"Users: {', '.join(users)}")
            enrichment_data["Users"] = users

        if agent.isUpToDate is not None:
            enrichment_parts.append(f"Update Status: {'Up to Date' if agent.isUpToDate else 'Update Required'}")

        if agent.activeThreats is not None:
            enrichment_parts.append(f"Active Threats: {agent.activeThreats}")

        if agent.infected is not None:
            enrichment_parts.append(f"Infection Status: {'Infected' if agent.infected else 'Clean'}")

        enrichments: list[DeviceEnrichmentObject] = []
        if enrichment_parts:
            enrichments.append(
                DeviceEnrichmentObject(
                    name="Device Details",
                    value=", ".join(enrichment_parts),
                    data=DeviceDataObject(**enrichment_data) if enrichment_data else None,
                )
            )

        return DeviceOCSFModel(
            activity_id=2,
            activity_name="Collect",
            category_name="Discovery",
            category_uid=5,
            class_name="Device Inventory Info",
            class_uid=5001,
            device=device,
            enrichments=enrichments if enrichments else None,
            time=timestamp,
            metadata=Metadata(
                product=Product(name="SentinelOne", vendor_name="SentinelOne", version=agent.agentVersion or "N/A"),
                version="1.6.0",
            ),
            severity="Informational",
            severity_id=1,
            type_name="Device Inventory Info: Collect",
            type_uid=500102,
        )

    def get_assets(self) -> Generator[DeviceOCSFModel]:
        """Generate device assets from SentinelOne.

        Yields:
            DeviceOCSFModel instances for each agent found in SentinelOne.
        """
        self.log("Starting SentinelOne device assets generator", level="info")

        agents = self.list_all_agents()
        self.log(f"Fetched {len(agents)} agents from SentinelOne", level="info")

        for agent in agents:
            try:
                yield self.map_fields(agent)
            except Exception as e:
                agent_id = getattr(agent, "id", "unknown")
                self.log(f"Error while mapping agent {agent_id}: {e}", level="error")
                continue
