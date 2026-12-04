import time
from collections.abc import Generator
from functools import cached_property
from typing import Any

from sekoia_automation.asset_connector.models.ocsf.device import DeviceOCSFModel

from google_module.asset_connector.base import GoogleWorkspaceAssetConnector, access_hint
from google_module.asset_connector.mappers import DeviceMapper
from google_module.asset_connector.models import CloudIdentityDevice, CloudIdentityDeviceUser

DEVICE_SCOPE = "https://www.googleapis.com/auth/cloud-identity.devices.readonly"


class GoogleWorkspaceDeviceAssetConnector(GoogleWorkspaceAssetConnector):
    """Collect Google Workspace devices and their users from the Cloud Identity API."""

    KIND = "device"
    ID_FIELD = "name"
    ACCESS_HINT = access_hint(DEVICE_SCOPE)

    CUSTOMER = "customers/my_customer"

    _users: dict[str, set[str]]

    @cached_property
    def cloud_identity(self) -> Any:
        """Cloud Identity API client, acting as the configured Google Workspace administrator."""
        return self._build_service("cloudidentity", "v1", DEVICE_SCOPE)

    def asset_fetch_cycle(self) -> None:
        """
        Run one cycle per `frequency`.

        The SDK waits only after a cycle without changes. Devices sync all day, so a large
        domain always has changes and would be listed again without any pause.
        """
        started = time.monotonic()
        super().asset_fetch_cycle()
        self._stop_event.wait(max(0.0, self.frequency - (time.monotonic() - started)))

    def _users_by_device(self) -> dict[str, set[str]]:
        """Return the emails of the users of each device, by device resource name."""
        users: dict[str, set[str]] = {}
        resource = self.cloud_identity.devices().deviceUsers()
        for raw_user in self._list(resource, "deviceUsers", parent="devices/-", customer=self.CUSTOMER, pageSize=20):
            user = CloudIdentityDeviceUser.model_validate(raw_user)
            # WIPED: the data and profile of the user were removed from the device
            if user.userEmail and user.managementState != "WIPED":
                users.setdefault(user.name.partition("/deviceUsers/")[0], set()).add(user.userEmail)
        return users

    def _raw_assets(self) -> Generator[dict[str, Any], None, None]:
        self._users = self._users_by_device()
        # The other view, COMPANY_INVENTORY, lists devices imported by an administrator, used or not
        yield from self._list(
            self.cloud_identity.devices(),
            "devices",
            customer=self.CUSTOMER,
            view="USER_ASSIGNED_DEVICES",
            pageSize=100,
        )
        self._users = {}  # Not kept in memory until the next cycle

    def _map(self, raw_asset: dict[str, Any]) -> DeviceOCSFModel | None:
        device = CloudIdentityDevice.model_validate(raw_asset)
        return DeviceMapper(device, sorted(self._users.get(device.name, ()))).map()

    def get_mapped_fields(self) -> dict[str, str]:
        """Return the Cloud Identity API -> OCSF field mapping used for schema-change fingerprinting."""
        return {
            "name": "device.uid",
            "serialNumber": "device.uid_alt",
            "hostname": "device.hostname, device.domain",
            "deviceType": "device.type, device.os.type",
            "osVersion": "device.os.name",
            "manufacturer": "device.vendor_name",
            "model": "device.model",
            "imei": "device.imei_list",
            "meid": "device.meid",
            "wifiMacAddresses": "device.network_interfaces.mac",
            "managementState": "device.is_managed",
            "ownerType": "device.is_personal",
            "createTime": "device.created_time",
            "lastSyncTime": "time, device.last_seen_time",
            "encryptionState": "enrichments.compliance.data.Storage_encryption",
            "deviceUsers.userEmail": "enrichments.compliance.data.Users",
        }
