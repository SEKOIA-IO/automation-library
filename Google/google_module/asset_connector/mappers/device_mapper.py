import time

from dateutil.parser import isoparse
from sekoia_automation.asset_connector.models.ocsf.base import Metadata, Product
from sekoia_automation.asset_connector.models.ocsf.device import (
    Device,
    DeviceDataObject,
    DeviceEnrichmentObject,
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
from sekoia_automation_models.hostname import split_hostname

from google_module.asset_connector.models import CloudIdentityDevice

DESKTOP = (DeviceTypeStr.DESKTOP, DeviceTypeId.DESKTOP)
MOBILE = (DeviceTypeStr.MOBILE, DeviceTypeId.MOBILE)
OTHER_OS = (OSTypeStr.OTHER, OSTypeId.OTHER)

DEVICE_TYPES = {
    "WINDOWS": (DESKTOP, (OSTypeStr.WINDOWS, OSTypeId.WINDOWS)),
    "MAC_OS": (DESKTOP, (OSTypeStr.MACOS, OSTypeId.MACOS)),
    "LINUX": (DESKTOP, (OSTypeStr.LINUX, OSTypeId.LINUX)),
    "CHROME_OS": (DESKTOP, OTHER_OS),
    "ANDROID": (MOBILE, (OSTypeStr.ANDROID, OSTypeId.ANDROID)),
    "IOS": (MOBILE, (OSTypeStr.IOS, OSTypeId.IOS)),
    "GOOGLE_SYNC": (MOBILE, OTHER_OS),
}
UNKNOWN_DEVICE_TYPE = ((DeviceTypeStr.OTHER, DeviceTypeId.OTHER), OTHER_OS)

# Any other value leaves the OCSF field empty
IS_PERSONAL = {"BYOD": True, "COMPANY": False}
IS_MANAGED = {
    "APPROVED": True,
    "BLOCKED": True,
    "PENDING": False,
    "UNPROVISIONED": False,
    "WIPING": False,
    "WIPED": False,
}
STORAGE_ENCRYPTION = {
    "ENCRYPTED": EncryptionObject(partitions={"full": "Enabled"}),
    "NOT_ENCRYPTED": EncryptionObject(partitions={"full": "Disabled"}),
}


class DeviceMapper:
    """Map one Cloud Identity device and the emails of its users to the OCSF Device Inventory Info model."""

    OCSF_VERSION = "1.6.0"

    def __init__(self, device: CloudIdentityDevice, users: list[str]) -> None:
        self.device = device
        self.users = users

    def map(self) -> DeviceOCSFModel | None:
        """Return None for a device without usable hostname: the platform cannot store it."""
        device = self.device
        hostname, domain = split_hostname(device.hostname)
        if hostname is None:
            return None

        (type_str, type_id), (os_type, os_type_id) = DEVICE_TYPES.get(device.deviceType or "", UNKNOWN_DEVICE_TYPE)
        last_seen = isoparse(device.lastSyncTime).timestamp() if device.lastSyncTime else None
        created = isoparse(device.createTime).timestamp() if device.createTime else None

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
            # A device that never synced is dated by its import as a company device, else by its collection
            time=last_seen or created or time.time(),
            metadata=Metadata(
                product=Product(name="Google Workspace", vendor_name="Google", version="N/A"),
                version=self.OCSF_VERSION,
            ),
            device=Device(
                uid=device.name.removeprefix("devices/"),
                uid_alt=device.serialNumber or None,
                hostname=hostname,
                domain=domain,
                type=type_str,
                type_id=type_id,
                os=OperatingSystem(name=device.osVersion or None, type=os_type, type_id=os_type_id),
                vendor_name=device.manufacturer or None,
                model=device.model or None,
                imei_list=[device.imei] if device.imei else None,
                meid=device.meid or None,
                network_interfaces=[
                    NetworkInterface(
                        mac=mac, type=NetworkInterfaceTypeStr.WIRELESS, type_id=NetworkInterfaceTypeId.WIRELESS
                    )
                    for mac in device.wifiMacAddresses or []
                ]
                or None,
                is_managed=IS_MANAGED.get(device.managementState or ""),
                is_personal=IS_PERSONAL.get(device.ownerType or ""),
                created_time=created,
                last_seen_time=last_seen,
            ),
            enrichments=[
                DeviceEnrichmentObject(
                    name="compliance",
                    value="hygiene",
                    data=DeviceDataObject(
                        Storage_encryption=STORAGE_ENCRYPTION.get(device.encryptionState or ""),
                        Users=self.users or None,
                    ),
                )
            ],
        )
