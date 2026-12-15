import json
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse

import pytest
from googleapiclient.discovery import build
from googleapiclient.http import HttpMockSequence

from google_module.asset_connector.device_assets import (
    DEVICE_SCOPE,
    GoogleWorkspaceDeviceAssetConnector,
)
from google_module.asset_connector.mappers import DeviceMapper
from google_module.asset_connector.models import CloudIdentityDevice

LAPTOP = {
    "name": "devices/laptop-1",
    "deviceId": "7c1f",
    "hostname": "LAPTOP-JANE.corp.example.com",
    "serialNumber": "PF3ABCDE",
    "wifiMacAddresses": ["00:00:5e:00:53:01"],
    "model": "ThinkPad X1",
    "manufacturer": "Lenovo",
    "osVersion": "Windows 10.0.22631",
    "deviceType": "WINDOWS",
    "ownerType": "COMPANY",
    "managementState": "APPROVED",
    "encryptionState": "ENCRYPTED",
    "createTime": "2025-01-10T08:00:00Z",
    "lastSyncTime": "2026-12-01T09:30:00.123456789Z",
}
MACBOOK = {
    "name": "devices/macbook-1",
    "hostname": "macbook-john",
    "deviceType": "MAC_OS",
    "ownerType": "BYOD",
    "encryptionState": "NOT_ENCRYPTED",
    "lastSyncTime": "2026-12-01T10:00:00Z",
}
PHONE = {"name": "devices/phone-1", "deviceType": "ANDROID", "lastSyncTime": "2026-12-01T10:00:00Z"}


def device_user(device, email, **fields):
    return {"name": f"{device['name']}/deviceUsers/{email}", "userEmail": email, **fields}


def map_device(device, users=()):
    return DeviceMapper(CloudIdentityDevice.model_validate(device), list(users)).map()


@pytest.fixture
def connector(build_asset_connector):
    return build_asset_connector(GoogleWorkspaceDeviceAssetConnector)


def serve(connector, *responses):
    """Answer the next API calls, in order, through the real client: it rejects unknown methods and parameters."""
    http = HttpMockSequence(
        [({"status": str(response.get("status", 200))}, json.dumps(response)) for response in responses]
    )
    connector.cloud_identity = build("cloudidentity", "v1", http=http)
    return http


def test_map_company_laptop():
    asset = map_device(LAPTOP, ["jane.doe@example.com"])

    assert (asset.class_uid, asset.type_uid) == (5001, 500102)
    assert asset.metadata.product.name == "Google Workspace"
    assert asset.time == asset.device.last_seen_time == 1796117400.123456
    device = asset.device
    assert (device.hostname, device.domain) == ("laptop-jane", "corp.example.com")
    assert (device.uid, device.uid_alt) == ("laptop-1", "PF3ABCDE")
    assert (device.type, device.os.type, device.os.name) == ("Desktop", "windows", "Windows 10.0.22631")
    assert (device.vendor_name, device.model) == ("Lenovo", "ThinkPad X1")
    assert (device.is_managed, device.is_personal) == (True, False)
    assert device.created_time == 1736496000.0
    assert [(nic.mac, nic.type) for nic in device.network_interfaces] == [("00:00:5e:00:53:01", "Wireless")]
    data = asset.enrichments[0].data
    assert data.Users == ["jane.doe@example.com"]
    assert data.Storage_encryption.partitions == {"full": "Enabled"}


def test_map_personal_device_with_few_fields():
    asset = map_device(MACBOOK)

    device = asset.device
    assert (device.type, device.os.type) == ("Desktop", "macos")
    assert (device.is_managed, device.is_personal) == (None, True)
    assert device.created_time is None
    assert device.network_interfaces is None and device.imei_list is None
    assert asset.enrichments[0].data.Users is None
    assert asset.enrichments[0].data.Storage_encryption.partitions == {"full": "Disabled"}


def test_device_that_never_synced_is_dated_by_its_enrollment():
    device = {key: value for key, value in LAPTOP.items() if key != "lastSyncTime"}

    asset = map_device(device)

    assert asset.time == asset.device.created_time == 1736496000.0
    assert asset.device.last_seen_time is None


def test_device_without_any_date_is_dated_by_its_collection():
    with patch("google_module.asset_connector.mappers.device_mapper.time") as clock:
        clock.time.return_value = 1800000000.0
        asset = map_device({key: value for key, value in MACBOOK.items() if key != "lastSyncTime"})

    assert asset.time == 1800000000.0
    assert asset.device.last_seen_time is None and asset.device.created_time is None


@pytest.mark.parametrize(
    "device_type,expected",
    [
        ("LINUX", ("Desktop", "linux")),
        ("CHROME_OS", ("Desktop", "other")),
        ("ANDROID", ("Mobile", "android")),
        ("IOS", ("Mobile", "ios")),
        ("GOOGLE_SYNC", ("Mobile", "other")),
        ("A_NEW_TYPE", ("Other", "other")),
        (None, ("Other", "other")),
    ],
)
def test_map_device_types(device_type, expected):
    device = map_device({**MACBOOK, "deviceType": device_type}).device

    assert (device.type, device.os.type) == expected


@pytest.mark.parametrize(
    "state,expected",
    [("APPROVED", True), ("BLOCKED", True), ("PENDING", False), ("WIPING", False), ("WIPED", False), (None, None)],
)
def test_map_management_states(state, expected):
    assert map_device({**MACBOOK, "managementState": state}).device.is_managed is expected


@pytest.mark.parametrize("hostname", [None, "", "localhost", "John's MacBook Pro"])
def test_device_without_usable_hostname_is_not_mapped(hostname):
    assert map_device({**MACBOOK, "hostname": hostname}) is None


def test_client_impersonates_admin(connector, credentials):
    with (
        patch("google_module.asset_connector.base.service_account.Credentials") as credentials_class,
        patch("google_module.asset_connector.base.build") as build_client,
    ):
        assert connector.cloud_identity is build_client.return_value

    credentials_class.from_service_account_info.assert_called_once_with(credentials, scopes=[DEVICE_SCOPE])
    delegated = credentials_class.from_service_account_info.return_value.with_subject
    delegated.assert_called_once_with("admin@example.com")
    build_client.assert_called_once_with(
        "cloudidentity", "v1", credentials=delegated.return_value, cache_discovery=False
    )


def test_get_assets_paginates_and_attaches_users(connector):
    http = serve(
        connector,
        {
            "deviceUsers": [
                device_user(LAPTOP, "jane.doe@example.com"),
                device_user(LAPTOP, "gone@example.com", managementState="WIPED"),
                device_user(LAPTOP, "leaving@example.com", managementState="WIPING"),
                device_user(LAPTOP, "unenrolled@example.com", managementState="UNENROLLED"),
                {"name": "devices/laptop-1/deviceUsers/no-email"},
            ],
            "nextPageToken": "users-2",
        },
        {"deviceUsers": [device_user(LAPTOP, "adam@example.com"), device_user(LAPTOP, "jane.doe@example.com")]},
        {"devices": [LAPTOP, PHONE], "nextPageToken": "devices-2"},
        {"devices": [MACBOOK]},
    )

    laptop, macbook = connector.get_assets()

    assert laptop.enrichments[0].data.Users == ["adam@example.com", "jane.doe@example.com"]
    assert macbook.enrichments[0].data.Users is None
    connector.log.assert_any_call("1 Google Workspace devices without a usable hostname not collected", level="info")
    connector.log.assert_called_with("2 new or changed devices, 0 skipped, out of 2 listed", level="info")
    urls = [urlparse(request[0]) for request in http.request_sequence]
    assert [url.path for url in urls] == ["/v1/devices/-/deviceUsers"] * 2 + ["/v1/devices"] * 2
    queries = [parse_qs(url.query) for url in urls]
    assert all(query["customer"] == ["customers/my_customer"] for query in queries)
    assert queries[1]["pageToken"] == ["users-2"] and queries[3]["pageToken"] == ["devices-2"]
    assert queries[2]["view"] == ["USER_ASSIGNED_DEVICES"]


def test_only_new_or_changed_devices_are_yielded(connector):
    serve(connector, {}, {"devices": [LAPTOP, MACBOOK]})
    assert len(list(connector.get_assets())) == 2
    connector.update_checkpoint()

    serve(connector, {"deviceUsers": [device_user(MACBOOK, "john@example.com")]}, {"devices": [LAPTOP, MACBOOK]})
    assert [asset.device.uid for asset in connector.get_assets()] == ["macbook-1"]

    with connector.context as cache:
        assert set(cache["known_devices"]) == {"laptop-1", "macbook-1"}


def test_device_without_any_date_is_not_pushed_again(connector):
    undated = {key: value for key, value in MACBOOK.items() if key != "lastSyncTime"}

    with patch("google_module.asset_connector.mappers.device_mapper.time") as clock:
        clock.time.return_value = 1800000000.0
        serve(connector, {}, {"devices": [undated]})
        assert len(list(connector.get_assets())) == 1
        connector.update_checkpoint()

        clock.time.return_value = 1800086400.0
        serve(connector, {}, {"devices": [undated]})
        assert list(connector.get_assets()) == []


def test_invalid_device_is_skipped(connector):
    serve(
        connector,
        {},
        {"devices": [{"name": "devices/broken", "hostname": "broken", "lastSyncTime": "yesterday"}, LAPTOP]},
    )

    assert [asset.device.uid for asset in connector.get_assets()] == ["laptop-1"]
    warnings = [call.args[0] for call in connector.log.call_args_list if call.kwargs["level"] == "warning"]
    assert len(warnings) == 1 and warnings[0].startswith("Skipping Google Workspace device devices/broken: ")


def test_access_denied_logs_the_error(connector):
    serve(connector, {"status": 403, "error": {"code": 403, "message": "denied", "status": "PERMISSION_DENIED"}})

    assert list(connector.get_assets()) == []
    message = connector.log.call_args_list[0].args[0]
    assert message.startswith("Google Workspace devices access denied: <HttpError 403")
    connector.log_exception.assert_not_called()


def test_waits_for_the_frequency_after_a_cycle_that_pushed(connector):
    connector._http_session = Mock()
    connector._http_session.post.return_value = Mock(status_code=200, json=Mock(return_value={}))
    connector._stop_event = Mock(is_set=Mock(return_value=False))
    serve(connector, {}, {"devices": [LAPTOP]})

    with patch("google_module.asset_connector.base.time") as clock:
        clock.monotonic.side_effect = [100.0, 160.0]
        connector.asset_fetch_cycle()

    (pushed,) = [call.kwargs["json"]["items"] for call in connector._http_session.post.call_args_list]
    assert [item["device"]["uid"] for item in pushed] == ["laptop-1"]
    connector._stop_event.wait.assert_called_once_with(86340.0)


def test_does_not_wait_twice_after_a_cycle_without_changes(connector):
    connector._stop_event = Mock(is_set=Mock(return_value=False))
    serve(connector, {}, {})

    with (
        patch("sekoia_automation.asset_connector.connector.time.sleep") as sleep,
        patch("google_module.asset_connector.base.time") as clock,
    ):
        clock.monotonic.side_effect = [0.0, 86400.5]
        connector.asset_fetch_cycle()

    sleep.assert_called_once()
    connector._stop_event.wait.assert_called_once_with(0.0)
