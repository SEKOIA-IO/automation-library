import json
import re
import signal
import time
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
import requests_mock
from pydantic.v1 import ValidationError
from sekoia_automation.asset_connector.models.ocsf.device import DeviceOCSFModel
from sekoia_automation.storage import PersistentJSON

from nozomi_networks import NozomiConfiguration, NozomiModule
from nozomi_networks.asset_connector.client import NozomiQueryError
from nozomi_networks.asset_connector.device_assets_sync import NozomiDeviceAssetSyncConnector
from nozomi_networks.sync_assets_action import SynchronizeAssetsAction

MODULE_PATH = Path(__file__).parents[1]
UUID = "00000000-0000-0000-0000-0000000000aa"
SEKOIA_URL = "https://api.sekoia.io"
PUSH_URL = f"{SEKOIA_URL}/api/v2/asset-management/asset-connector/{UUID}"
LOGS_URL = f"{SEKOIA_URL}/api/v1/symphony/connector-configurations/{UUID}/logs"

GUARDIAN_URL = "https://guardian.example.com"
SIGN_IN_URL = f"{GUARDIAN_URL}/api/open/sign_in"
QUERY_URL = f"{GUARDIAN_URL}/api/open/query/do"

ARGUMENTS = {
    "asset_connector_uuid": UUID,
    "connector_configuration_token": "configuration-token",
    "sekoia_base_url": SEKOIA_URL,
    "sekoia_api_key": "api-key",
    "batch_size": 1,
}


def build_asset(index: int, created_at: int) -> dict[str, Any]:
    return {
        "id": f"00000000-0000-0000-0000-00000000000{index}",
        "name": f"plc-{index}.example.com",
        "type": "controller",
        "ip": [f"192.0.2.{index}"],
        "mac_address": [f"00:00:5e:00:53:0{index}"],
        "created_at": str(created_at),
    }


ASSETS = [build_asset(1, 1700000000001), build_asset(2, 1700000000002), build_asset(3, 1700000000003)]


def answer_query(assets: list[dict[str, Any]]):
    """Answer the N2QL assets query, applying its `created_at` lower bound like the Guardian/CMC API."""

    def callback(request, context) -> dict[str, Any]:
        query = request.qs["query"][0]
        match = re.search(r"created_at (>=|>) (\d+)", query)
        assert match, query
        operator, bound = match.group(1), int(match.group(2))
        matching = [
            asset
            for asset in assets
            if int(asset["created_at"]) > bound or (operator == ">=" and int(asset["created_at"]) == bound)
        ]
        return {"result": sorted(matching, key=lambda asset: int(asset["created_at"]))}

    return callback


@pytest.fixture
def api():
    with requests_mock.Mocker() as mock:
        mock.post(SIGN_IN_URL, json={"access_token": "jwt", "token_type": "Bearer"})
        mock.get(QUERY_URL, json=answer_query(ASSETS))
        mock.post(PUSH_URL, json={})
        mock.post(LOGS_URL)
        yield mock


@pytest.fixture
def build_action(tmp_path):
    def build(stop_after: int | None = None, wait_for_stop: bool = False, max_duration: float | None = None):
        class FakeSyncConnector(NozomiDeviceAssetSyncConnector):
            def get_assets(self) -> Generator[DeviceOCSFModel, None, None]:
                for index, asset in enumerate(super().get_assets()):
                    if index == stop_after:
                        self.stop()
                    if wait_for_stop:
                        self._stop_event.wait(5)
                    yield asset

        class FakeSyncAction(SynchronizeAssetsAction):
            connector_class = FakeSyncConnector
            MAX_DURATION = max_duration or SynchronizeAssetsAction.MAX_DURATION  # type: ignore[assignment]

        module = NozomiModule()
        module.configuration = NozomiConfiguration(key_name="key-name", key_token="key-token", base_url=GUARDIAN_URL)
        return FakeSyncAction(module, data_path=tmp_path)

    return build


def requests_to(api, url: str) -> list:
    return [request for request in api.request_history if request.url.split("?")[0] == url]


def sent_logs(api) -> list[dict[str, Any]]:
    return [log for request in requests_to(api, LOGS_URL) for log in request.json()["logs"]]


def pushed_uids(api) -> list[str]:
    return [item["device"]["uid"] for request in requests_to(api, PUSH_URL) for item in request.json()["items"]]


def read_context(path: Path) -> dict[str, Any]:
    with PersistentJSON("device_context.json", path) as cache:
        return dict(cache)


def write_lock(path: Path, run_id: str, expires_in: float) -> None:
    path.mkdir(parents=True, exist_ok=True)
    with PersistentJSON(SynchronizeAssetsAction.LOCK_FILE, path) as lock:
        lock.update(run_id=run_id, expires_at=time.time() + expires_in)


def test_run_pushes_assets_to_the_connector_configuration(build_action, api, tmp_path):
    results = build_action().run(ARGUMENTS)

    assert results == {"fetched": 3, "pushed_batches": 3, "failed_batches": 0, "has_more": False}
    pushes = requests_to(api, PUSH_URL)
    assert len(pushes) == 3
    assert pushes[0].headers["Authorization"] == "Bearer api-key"
    assert pushes[0].headers["User-Agent"] == f"sekoiaio-asset-connector-{UUID}"
    assert pushed_uids(api) == [asset["id"] for asset in ASSETS]
    # The Guardian/CMC is read with the module configuration
    assert requests_to(api, SIGN_IN_URL)[0].json() == {"key_name": "key-name", "key_token": "key-token"}
    assert read_context(tmp_path / UUID) == {
        "most_recent_created_at_ms": 1700000000003,
        "most_recent_ids": [ASSETS[2]["id"]],
    }


def test_run_sends_the_logs_to_the_connector_configuration(build_action, api):
    build_action().run(ARGUMENTS)

    logs = requests_to(api, LOGS_URL)
    assert logs
    assert logs[-1].headers["Authorization"] == "Bearer configuration-token"
    assert any("Starting a new asset fetch cycle" in log["message"] for log in sent_logs(api))


def test_next_run_only_pushes_the_new_assets(build_action, api, tmp_path):
    build_action().run(ARGUMENTS)
    new_asset = build_asset(4, 1700000000003)  # same created_at as the last collected asset
    api.get(QUERY_URL, json=answer_query([*ASSETS, new_asset]))
    api.reset_mock()

    results = build_action().run(ARGUMENTS)

    assert results["fetched"] == 1
    assert pushed_uids(api) == [new_asset["id"]]
    assert read_context(tmp_path / UUID)["most_recent_ids"] == sorted([ASSETS[2]["id"], new_asset["id"]])


def test_two_configurations_keep_their_own_checkpoint(build_action, api, tmp_path):
    build_action().run(ARGUMENTS)
    other_uuid = "11111111-1111-1111-1111-111111111111"
    api.post(f"{SEKOIA_URL}/api/v2/asset-management/asset-connector/{other_uuid}", json={})
    api.post(f"{SEKOIA_URL}/api/v1/symphony/connector-configurations/{other_uuid}/logs")

    results = build_action().run({**ARGUMENTS, "asset_connector_uuid": other_uuid})

    assert results["fetched"] == 3


def test_stopped_cycle_does_not_advance_the_checkpoint(build_action, api, tmp_path):
    results = build_action(stop_after=1).run(ARGUMENTS)

    assert results == {"fetched": 1, "pushed_batches": 1, "failed_batches": 0, "has_more": False}
    assert len(requests_to(api, PUSH_URL)) == 1
    assert read_context(tmp_path / UUID) == {}
    assert any(
        log["level"] == "warning" and "was stopped" in log["message"] and "checkpoint was not" in log["message"]
        for log in sent_logs(api)
    )


def test_run_warns_when_the_time_limit_is_reached(build_action, api, tmp_path):
    results = build_action(wait_for_stop=True, max_duration=0.05).run(ARGUMENTS)

    assert results["has_more"] is False
    assert not requests_to(api, PUSH_URL)
    assert read_context(tmp_path / UUID) == {}
    assert any(log["level"] == "warning" and "time limit" in log["message"] for log in sent_logs(api))


def test_run_reports_a_failed_push(build_action, api, tmp_path):
    api.post(PUSH_URL, [{"status_code": 200, "json": {}}, {"status_code": 400, "json": {}}])

    action = build_action()
    results = action.run(ARGUMENTS)

    # The cycle stops at the first failed batch: the run ends in error and still returns its counters
    assert results == {"fetched": 2, "pushed_batches": 1, "failed_batches": 1, "has_more": False}
    assert action.error_message == "A batch of assets could not be pushed to Sekoia.io"
    assert read_context(tmp_path / UUID) == {}
    assert any(log["level"] == "warning" and "could not be pushed" in log["message"] for log in sent_logs(api))


def test_run_raises_and_logs_when_the_guardian_rejects_the_key(build_action, api, tmp_path):
    api.post(SIGN_IN_URL, status_code=401, text="Unauthorized")

    with pytest.raises(NozomiQueryError):
        build_action().run(ARGUMENTS)

    assert not requests_to(api, PUSH_URL)
    assert read_context(tmp_path / UUID) == {}
    assert any(log["level"] == "error" and "Sign-in failed" in log["message"] for log in sent_logs(api))


def test_run_is_skipped_while_another_run_holds_the_lock(build_action, api, tmp_path):
    write_lock(tmp_path / UUID, "other-run", expires_in=60)

    action = build_action()
    results = action.run(ARGUMENTS)

    assert results == {"fetched": 0, "pushed_batches": 0, "failed_batches": 0, "has_more": False}
    assert action.error_message is None
    assert not requests_to(api, PUSH_URL)
    with PersistentJSON(SynchronizeAssetsAction.LOCK_FILE, tmp_path / UUID) as lock:
        assert lock["run_id"] == "other-run"


def test_run_takes_an_expired_lock_and_releases_it(build_action, api, tmp_path):
    write_lock(tmp_path / UUID, "killed-run", expires_in=-1)

    results = build_action().run(ARGUMENTS)

    assert results["fetched"] == 3
    with PersistentJSON(SynchronizeAssetsAction.LOCK_FILE, tmp_path / UUID) as lock:
        assert dict(lock) == {}


def test_run_requires_the_connector_configuration(build_action, api):
    arguments = dict(ARGUMENTS)
    del arguments["connector_configuration_token"]

    with pytest.raises(ValidationError):
        build_action().run(arguments)

    assert not api.request_history


def test_run_restores_the_signal_handlers(build_action, api):
    def handler(*_):
        pass

    previous = signal.signal(signal.SIGTERM, handler)
    try:
        build_action().run(ARGUMENTS)

        assert signal.getsignal(signal.SIGTERM) is handler
    finally:
        signal.signal(signal.SIGTERM, previous)


def test_retry_stops_when_the_connector_is_stopped(tmp_path):
    connector = NozomiDeviceAssetSyncConnector(module=NozomiModule(), data_path=tmp_path)
    connector.stop()
    attempts = 0

    with pytest.raises(ConnectionError):
        for attempt in connector._retry():
            with attempt:
                attempts += 1
                raise ConnectionError("Sekoia.io is unreachable")

    assert attempts == 1


def test_connector_manifest_declares_the_on_premise_action():
    connector = json.loads((MODULE_PATH / "connector_nozomi_device_assets.json").read_text())
    action = json.loads((MODULE_PATH / "action_synchronize_assets.json").read_text())

    assert connector["execution_modes"] == ["cloud", "on_premise"]
    assert connector["on_premise_action"] == action["uuid"]
    assert action["internal"] is True
    assert {"asset_connector_uuid", "connector_configuration_token"} <= set(action["arguments"]["required"])
    assert f'"{action["docker_parameters"]}"' in (MODULE_PATH / "main.py").read_text()
