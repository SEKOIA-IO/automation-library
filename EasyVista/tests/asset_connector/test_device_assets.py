import itertools
import re
from unittest.mock import Mock, patch

import pytest
from sekoia_automation.asset_connector.models.connector import AssetList
from sekoia_automation.asset_connector.models.ocsf.device import DeviceTypeId
from sekoia_automation.exceptions import AssetConnectorRateLimitError
from tenacity import Retrying, stop_after_attempt

from easyvista_modules import EasyVistaModule
from easyvista_modules.asset_connector.device_assets import (
    ASSET_FIELDS,
    KNOWN_DEVICES_KEY,
    EasyVistaDeviceAssetConnector,
)
from easyvista_modules.asset_connector.models import EasyVistaAsset

API_URL = "https://company.easyvista.com/api/v1/50004/assets"
PUSH_URL = re.compile(r"https://api\.sekoia\.io/api/v2/asset-management/asset-connector/.*")

# GET /assets record, based on the EasyVista documentation sample
SERVER = {
    "HREF": f"{API_URL}/9479",
    "ASSET_ID": "9479",
    "ASSET_LABEL": "Web server",
    "ASSET_TAG": "00000000-0000-4000-8000-000000009479",
    "SERIAL_NUMBER": "SN-0000-9479",
    "NETWORK_IDENTIFIER": "SRV-WEB01.corp.example.com",
    "SERVER_TYPE_ID": "2",
    "DEPARTMENT_ID": "5",
    "DEPARTMENT_PATH": "IT/Infrastructure",
    "ENTRY_DATE": "2018-06-01",
    "INSTALLATION_DATE": "2018-07-03",
    "LAST_UPDATE": "2026-10-01T06:17:46.297-05:00",
    "LAST_AUTOMATIC_DISCOVERY": "2026-10-30T08:00:00.000+01:00",
    "REMOVED_DATE": "",
    "RECYCLED_DATE": "",
    "LOCATION": {"HREF": "", "CITY": "Paris", "LOCATION_PATH": "Europe/France/Paris", "LOCATION_ID": "66"},
    "DEPARTMENT": {"DEPARTMENT_ID": "5", "DEPARTMENT_PATH": "IT/Infrastructure"},
    "EMPLOYEE": {"E_MAIL": "jane.doe@example.com", "LAST_NAME": "Doe"},
    "CATALOG_ASSET": {"ARTICLE_MODEL": "PowerEdge 860", "SMBIOS_NAME": "PowerEdge 860", "CATALOG_ID": "3544"},
}

LAPTOP = {
    "ASSET_ID": "10370",
    "ASSET_LABEL": "",
    "ASSET_TAG": "TAG-10370",
    "SERIAL_NUMBER": " -",
    "NETWORK_IDENTIFIER": "LAPTOP42",
    "SERVER_TYPE_ID": "",
    "INSTALLATION_DATE": "",
    "LAST_UPDATE": "",
    "LOCATION": {"CITY": ""},
    "EMPLOYEE": {"E_MAIL": ""},
}

LICENSE = {"ASSET_ID": "20001", "ASSET_LABEL": "Office 365 E3", "NETWORK_IDENTIFIER": " -"}
REMOVED = {**LAPTOP, "ASSET_ID": "30001", "NETWORK_IDENTIFIER": "OLDPC", "REMOVED_DATE": "2025-01-31"}


def page(records, next_offset=None, total=None):
    payload = {
        "record_count": str(len(records)),
        "total_record_count": str(len(records) if total is None else total),
        "records": records,
    }
    if next_offset is not None:
        payload["@next"] = f"{API_URL}?offset={next_offset}&max_rows=100"
    return {"json": payload}


def pushed_uids(requests_mock):
    return [
        item["device"]["uid"]
        for request in requests_mock.request_history
        if request.method == "POST"
        for item in request.json()["items"]
    ]


def connector_list(device):
    return AssetList(version=1, items=[device])


def logged(connector):
    return [call.kwargs.get("message") or call.args[0] for call in connector.log.call_args_list]


def known_devices(connector):
    with connector.context as cache:
        return cache.get(KNOWN_DEVICES_KEY)


@pytest.fixture
def connector(tmp_path):
    module = EasyVistaModule()
    module.configuration = {
        "base_url": "https://company.easyvista.com/",
        "tenant_id": "50004",
        "token": "token",
    }
    connector = EasyVistaDeviceAssetConnector(module=module, data_path=tmp_path)
    connector.configuration = {
        "sekoia_base_url": "https://api.sekoia.io",
        "sekoia_api_key": "api-key",
        "frequency": 86400,
        "batch_size": 1,
    }
    connector.log = Mock()
    connector.log_exception = Mock()
    return connector


@pytest.fixture
def no_wait(connector):
    """Patch the waits of the SDK and of the connector; yields the mock of the connector wait."""
    with (
        patch("sekoia_automation.asset_connector.connector.time.sleep"),
        patch.object(connector._stop_event, "wait") as wait,
    ):
        yield wait


def map_device(record):
    return EasyVistaDeviceAssetConnector.map_fields(EasyVistaAsset.model_validate(record))


def test_map_server():
    asset = map_device(SERVER)
    device = asset.device

    assert device.uid == "9479"
    assert device.hostname == "srv-web01"
    assert device.domain == "corp.example.com"
    assert device.name == "SRV-WEB01.corp.example.com"
    assert device.desc == "Web server"
    assert device.type_id == DeviceTypeId.SERVER
    assert device.uid_alt == "SN-0000-9479"
    assert device.model == "PowerEdge 860"
    assert device.location.city == "Paris"
    assert device.groups[0].uid == "5"
    assert device.groups[0].name == "IT/Infrastructure"
    assert device.created_time == device.first_seen_time == 1530576000.0
    assert device.last_seen_time == 1793343600.0
    assert device.is_managed is None
    assert asset.time == 1790853466.297
    assert asset.metadata.product.name == "EasyVista Service Manager"
    assert asset.enrichments[0].data.Users == ["jane.doe@example.com"]
    assert asset.enrichments[0].data.Full_qualified_domain_name == "srv-web01.corp.example.com"


def test_map_empty_values():
    asset = map_device(LAPTOP)
    device = asset.device

    assert device.hostname == "laptop42"
    assert device.domain is None
    assert device.type_id == DeviceTypeId.UNKNOWN
    assert device.uid_alt == "TAG-10370"
    assert device.desc is None
    assert device.model is None
    assert device.location is None
    assert device.groups is None
    assert device.created_time is None
    assert asset.enrichments is None
    assert asset.time > 0


@pytest.mark.parametrize("network_identifier", [" -", "unknown", "10.0.0.1", "host..local"])
def test_map_without_usable_network_identifier(network_identifier):
    assert map_device({**LICENSE, "NETWORK_IDENTIFIER": network_identifier}) is None


@pytest.mark.parametrize("network_identifier", ["host..example.com", "srv_01.example.com"])
def test_map_leaves_out_an_invalid_domain(network_identifier):
    asset = map_device({**LAPTOP, "NETWORK_IDENTIFIER": network_identifier})

    assert asset.device.hostname == network_identifier.split(".")[0]
    assert asset.device.domain is None
    assert asset.enrichments is None


def test_unparsable_date_is_dropped():
    asset = EasyVistaAsset.model_validate({**LAPTOP, "INSTALLATION_DATE": "03/07/2018"})
    assert asset.INSTALLATION_DATE is None


def test_get_assets_paginates_with_the_original_parameters(connector, requests_mock):
    mock = requests_mock.get(API_URL, [page([SERVER], next_offset=100), page([LAPTOP])])
    connector.configuration.search = "CATALOG_ID:3544"

    assets = list(connector.get_assets())

    assert [asset.device.uid for asset in assets] == ["9479", "10370"]
    first, second = mock.request_history
    assert first.headers["Authorization"] == "Bearer token"
    assert first.qs["fields"] == [",".join(ASSET_FIELDS).lower()]
    assert first.qs["search"] == ["catalog_id:3544"]
    assert first.qs["max_rows"] == ["100"]
    assert "offset" not in first.qs
    assert second.qs["offset"] == ["100"]
    assert second.qs["search"] == ["catalog_id:3544"]


def test_get_assets_paginates_without_next_link(connector, requests_mock):
    """Before EV Service Manager 2024.3, pages have no @next: the offset follows total_record_count"""
    mock = requests_mock.get(API_URL, [page([SERVER, LAPTOP], total=3), page([{**LAPTOP, "ASSET_ID": "3"}], total=3)])

    assert [asset.device.uid for asset in connector.get_assets()] == ["9479", "10370", "3"]
    assert [request.qs.get("offset") for request in mock.request_history] == [None, ["2"]]
    assert connector._listing_complete is True


def test_get_assets_paginates_without_next_link_nor_total(connector, requests_mock):
    """Without @next nor total_record_count, a full page is not the last one"""
    full = [{**LAPTOP, "ASSET_ID": str(uid)} for uid in range(100)]
    pages = [{"json": {"records": full}}, {"json": {"records": [SERVER]}}]
    mock = requests_mock.get(API_URL, pages)

    assert len(list(connector.get_assets())) == 101
    assert [request.qs.get("offset") for request in mock.request_history] == [None, ["100"]]
    assert connector._listing_complete is True


def test_get_assets_stops_when_next_does_not_move(connector, requests_mock):
    requests_mock.get(API_URL, [page([SERVER], next_offset=100), page([LAPTOP], next_offset=100)])

    assert len(list(connector.get_assets())) == 2
    # An @next that does not move is not the end of the listing: the cache is merged, not replaced
    assert connector._listing_complete is False


def test_get_assets_stops_on_an_empty_page_with_a_next_link(connector, requests_mock):
    mock = requests_mock.get(API_URL, [page([SERVER], next_offset=100), page([], next_offset=200)])

    assert len(list(connector.get_assets())) == 1
    assert mock.call_count == 2
    assert connector._listing_complete is True


def test_get_assets_skips_removed_licenses_and_invalid(connector, requests_mock):
    requests_mock.get(API_URL, **page([SERVER, LICENSE, REMOVED, {"ASSET_LABEL": "no id"}]))

    assert [asset.device.uid for asset in connector.get_assets()] == ["9479"]
    assert connector._skipped == {"removed": 1, "no_hostname": 1, "invalid": 1}


def test_invalid_asset_is_logged_without_its_values(connector, requests_mock):
    requests_mock.get(API_URL, **page([{**SERVER, "EMPLOYEE": "jane.doe@example.com"}]))

    assert list(connector.get_assets()) == []
    message = connector.log.call_args_list[0].args[0]
    assert "EMPLOYEE" in message
    assert "jane.doe" not in message


def test_unmappable_asset_validation_error_is_skipped(connector, requests_mock):
    requests_mock.get(API_URL, **page([SERVER, {**LAPTOP, "ASSET_ID": "10370"}]))
    original = EasyVistaDeviceAssetConnector.map_fields

    def map_or_fail(asset):
        if asset.ASSET_ID == "10370":
            EasyVistaAsset.model_validate({})  # raises a ValidationError
        return original(asset)

    with patch.object(EasyVistaDeviceAssetConnector, "map_fields", side_effect=map_or_fail):
        assert [asset.device.uid for asset in connector.get_assets()] == ["9479"]
    assert connector._skipped == {"unmappable": 1}


def test_get_assets_yields_only_new_or_changed_devices(connector, requests_mock):
    requests_mock.get(API_URL, **page([SERVER, LAPTOP]))
    requests_mock.post(PUSH_URL, json={})
    for device in connector.get_assets():
        connector.push_assets_to_sekoia(connector_list(device))

    requests_mock.get(API_URL, **page([SERVER, {**LAPTOP, "ASSET_LABEL": "Renamed"}]))
    assert [asset.device.uid for asset in connector.get_assets()] == ["10370"]


def test_device_with_a_new_last_update_is_pushed_again(connector, requests_mock):
    requests_mock.get(API_URL, **page([SERVER, LAPTOP]))
    requests_mock.post(PUSH_URL, json={})
    for device in connector.get_assets():
        connector.push_assets_to_sekoia(connector_list(device))

    # LAPTOP has no LAST_UPDATE: its `time` is the collection time and does not change its fingerprint
    requests_mock.get(API_URL, **page([{**SERVER, "LAST_UPDATE": "2026-11-02T09:00:00.000+01:00"}, LAPTOP]))
    assert [asset.device.uid for asset in connector.get_assets()] == ["9479"]


def test_unchanged_cycle_drops_deleted_devices(connector, requests_mock, no_wait):
    with connector.context as cache:
        cache[KNOWN_DEVICES_KEY] = {"deleted": "fingerprint"}
    requests_mock.get(API_URL, **page([SERVER]))
    requests_mock.post(PUSH_URL, json={})
    connector.asset_fetch_cycle()

    requests_mock.get(API_URL, **page([SERVER]))
    assert list(connector.get_assets()) == []
    assert set(known_devices(connector)) == {"9479"}


@pytest.mark.parametrize(
    "response",
    [
        {"status_code": 401, "json": {"error": "Invalid Login/Password"}},
        {"status_code": 200, "json": {"error": "Bad Request"}},
        {"status_code": 590, "json": {"error": "Bad Request"}},
        # A 2xx page without a list of records is not an empty inventory
        {"status_code": 200, "json": {"record_count": "0"}},
        {"status_code": 200, "json": {"records": None, "total_record_count": "2"}},
    ],
)
def test_api_error_keeps_known_devices(connector, requests_mock, response):
    with connector.context as cache:
        cache[KNOWN_DEVICES_KEY] = {"known": "fingerprint"}
    requests_mock.get(API_URL, **response)

    with pytest.raises(RuntimeError):
        list(connector.get_assets())
    assert connector._cycle_failed is True
    assert known_devices(connector) == {"known": "fingerprint"}


def test_empty_inventory_drops_known_devices(connector, requests_mock):
    with connector.context as cache:
        cache[KNOWN_DEVICES_KEY] = {"known": "fingerprint"}
    requests_mock.get(API_URL, json={"record_count": "0", "total_record_count": "0"})

    assert list(connector.get_assets()) == []
    assert known_devices(connector) == {}


def test_stop_during_listing_merges_the_cache(connector, requests_mock):
    with connector.context as cache:
        cache[KNOWN_DEVICES_KEY] = {"known": "fingerprint"}
    requests_mock.get(API_URL, [page([SERVER], next_offset=100), page([LAPTOP])])
    requests_mock.post(PUSH_URL, json={})

    assets = connector.get_assets()
    connector.push_assets_to_sekoia(connector_list(next(assets)))
    connector.stop()
    assert list(assets) == []

    assert set(known_devices(connector)) == {"known", "9479"}


def test_reset_checkpoint(connector):
    with connector.context as cache:
        cache[KNOWN_DEVICES_KEY] = {"known": "fingerprint"}

    connector.reset_checkpoint()

    assert known_devices(connector) is None


def test_fetch_cycle_pushes_changes_once_then_waits(connector, requests_mock, no_wait):
    requests_mock.get(API_URL, **page([SERVER, LAPTOP]))
    requests_mock.post(PUSH_URL, json={})

    connector.asset_fetch_cycle()
    # The cycle pushed devices: the connector waits for the rest of the frequency
    assert no_wait.call_count == 1
    assert 0 < no_wait.call_args.args[0] <= 86400

    connector.asset_fetch_cycle()
    # Nothing changed: the SDK waits, not the connector
    assert no_wait.call_count == 1

    assert pushed_uids(requests_mock) == ["9479", "10370"]
    assert set(known_devices(connector)) == {"9479", "10370"}


def test_no_wait_when_the_cycle_outlasted_the_frequency(connector, requests_mock, no_wait):
    requests_mock.get(API_URL, **page([SERVER]))
    requests_mock.post(PUSH_URL, json={})

    # time.monotonic is also read by the HTTP stack: every read after the first is past the frequency
    clock = itertools.chain([0], itertools.repeat(100000))
    with patch("easyvista_modules.asset_connector.device_assets.time.monotonic", side_effect=lambda: next(clock)):
        connector.asset_fetch_cycle()

    no_wait.assert_not_called()


def test_devices_of_a_failed_push_are_retried_after_a_backoff(connector, requests_mock, no_wait):
    requests_mock.get(API_URL, **page([SERVER, LAPTOP]))
    requests_mock.post(
        PUSH_URL,
        [
            {"status_code": 500, "json": {"message": "error", "code": "error"}},
            {"json": {}},
            {"status_code": 503, "json": {"message": "error", "code": "error"}},
            {"json": {}},
        ],
    )

    connector.asset_fetch_cycle()
    connector.asset_fetch_cycle()
    connector.asset_fetch_cycle()

    assert pushed_uids(requests_mock) == ["9479", "10370", "9479", "9479"]
    # A wait after each failed cycle, doubled, then the rest of the frequency after the successful one
    waits = [call.args[0] for call in no_wait.call_args_list]
    assert waits[:2] == [60, 120]
    assert 0 < waits[2] <= 86400
    assert connector._consecutive_failures == 0
    assert set(known_devices(connector)) == {"9479", "10370"}


@pytest.mark.parametrize("status_code", [400, 413, 422])
def test_device_refused_by_sekoia_is_dropped(connector, requests_mock, no_wait, status_code):
    connector.configuration.batch_size = 2
    requests_mock.get(API_URL, **page([SERVER, LAPTOP]))

    def refuse_the_server(request, context):
        if any(item["device"]["uid"] == "9479" for item in request.json()["items"]):
            context.status_code = status_code
            return {"message": "refused", "code": "refused"}
        return {}

    requests_mock.post(PUSH_URL, json=refuse_the_server)

    connector.asset_fetch_cycle()

    # The refused batch is pushed again one device at a time
    assert pushed_uids(requests_mock) == ["9479", "10370", "9479", "10370"]
    assert any("9479" in message and "dropped" in message for message in logged(connector))
    # The refused device counts as sent: the next cycle neither pushes it nor loops
    assert set(known_devices(connector)) == {"9479", "10370"}
    assert connector._cycle_failed is False

    connector.asset_fetch_cycle()
    assert len(pushed_uids(requests_mock)) == 4


def test_push_exception_backs_off_and_keeps_devices(connector, requests_mock, no_wait):
    requests_mock.get(API_URL, **page([SERVER]))
    requests_mock.post(PUSH_URL, exc=ConnectionError("down"))

    # The SDK retries a failed POST for an hour: one attempt is enough here
    with (
        patch.object(
            EasyVistaDeviceAssetConnector, "_retry", return_value=Retrying(stop=stop_after_attempt(1), reraise=True)
        ),
        pytest.raises(ConnectionError),
    ):
        connector.asset_fetch_cycle()

    no_wait.assert_called_once_with(60)
    assert not known_devices(connector)


def test_rate_limit_is_left_to_the_sdk(connector, requests_mock, no_wait):
    requests_mock.get(API_URL, **page([SERVER]))
    requests_mock.post(PUSH_URL, status_code=429, headers={"Retry-After": "30"})

    with pytest.raises(AssetConnectorRateLimitError):
        connector.asset_fetch_cycle()

    no_wait.assert_not_called()
    assert not known_devices(connector)


def test_listing_failure_after_changes_backs_off(connector, requests_mock, no_wait):
    requests_mock.get(API_URL, [page([SERVER], next_offset=100), {"status_code": 590, "json": {"error": "down"}}])
    requests_mock.post(PUSH_URL, json={})

    with pytest.raises(RuntimeError, match="590"):
        connector.asset_fetch_cycle()

    no_wait.assert_called_once_with(60)
    # The pushed device is saved, the cache is merged since the listing is incomplete
    assert set(known_devices(connector)) == {"9479"}


def test_listing_failure_backs_off_then_recovers(connector, requests_mock, no_wait):
    """An EasyVista outage is retried after 60 s, 120 s…, not a whole frequency later"""
    requests_mock.get(
        API_URL,
        [{"status_code": 590, "json": {"error": "down"}}, {"status_code": 503, "json": {"error": "down"}}, page([])],
    )

    with patch("sekoia_automation.asset_connector.connector.time.sleep") as sdk_sleep:
        for _ in range(2):
            with pytest.raises(RuntimeError):
                connector.asset_fetch_cycle()
        assert [call.args[0] for call in no_wait.call_args_list] == [60, 120]
        sdk_sleep.assert_not_called()

        connector.asset_fetch_cycle()
        # Nothing to push: the SDK waits for the frequency
        sdk_sleep.assert_called_once()
    assert connector._consecutive_failures == 0


def test_backoff_is_capped_to_the_frequency(connector, requests_mock, no_wait):
    requests_mock.get(API_URL, status_code=590, json={"error": "down"})
    connector._consecutive_failures = 20

    with pytest.raises(RuntimeError):
        connector.asset_fetch_cycle()

    no_wait.assert_called_once_with(86400)


def test_get_mapped_fields_covers_the_requested_fields(connector):
    sources = {key.split(".")[0] for key in connector.get_mapped_fields()}
    assert sources <= set(ASSET_FIELDS)


def test_push_status_hook_is_installed_on_the_sdk_session(connector):
    session = connector._http_session

    assert session.headers["Authorization"] == "Bearer api-key"
    assert connector._record_push_status in session.hooks["response"]
