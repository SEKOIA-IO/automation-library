import json
import re
import signal
import time
from collections.abc import Generator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import requests
import requests_mock
from pydantic.v1 import ValidationError
from sekoia_automation.asset_connector.models.ocsf.device import DeviceOCSFModel
from sekoia_automation.storage import PersistentJSON
from sekoia_automation.trigger import Trigger
from tenacity import wait_none

from nozomi_networks import NozomiConfiguration, NozomiModule
from nozomi_networks.asset_connector.client import NozomiQueryClient, NozomiQueryError, NozomiQueryStoppedError
from nozomi_networks.asset_connector.device_assets_sync import NozomiDeviceAssetSyncConnector, retry_after_seconds
from nozomi_networks.asset_connector.exceptions import AssetConnectorStoppedError, RetryableStatusError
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


def test_stopped_cycle_resumes_from_the_last_pushed_batch(build_action, api, tmp_path):
    results = build_action(stop_after=1).run(ARGUMENTS)

    assert results == {"fetched": 1, "pushed_batches": 1, "failed_batches": 0, "has_more": True}
    assert pushed_uids(api) == [ASSETS[0]["id"]]
    assert read_context(tmp_path / UUID) == {
        "most_recent_created_at_ms": 1700000000001,
        "most_recent_ids": [ASSETS[0]["id"]],
    }
    assert any(
        log["level"] == "warning" and "was stopped" in log["message"] and "last pushed batch" in log["message"]
        for log in sent_logs(api)
    )
    api.reset_mock()

    results = build_action().run(ARGUMENTS)

    assert results == {"fetched": 2, "pushed_batches": 2, "failed_batches": 0, "has_more": False}
    assert pushed_uids(api) == [ASSETS[1]["id"], ASSETS[2]["id"]]


def test_checkpoint_keeps_the_ids_of_a_timestamp_split_across_batches(build_action, api, tmp_path):
    # Three assets share a `created_at`: the run stops after pushing the first two
    assets = [build_asset(1, 1700000000001), build_asset(2, 1700000000001), build_asset(3, 1700000000001)]
    api.get(QUERY_URL, json=answer_query(assets))

    build_action(stop_after=2).run(ARGUMENTS)

    assert read_context(tmp_path / UUID) == {
        "most_recent_created_at_ms": 1700000000001,
        "most_recent_ids": [assets[0]["id"], assets[1]["id"]],
    }
    api.reset_mock()

    build_action().run(ARGUMENTS)

    assert pushed_uids(api) == [assets[2]["id"]]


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
    # The checkpoint stops at the last pushed batch: the next run pushes the failed batch again
    assert read_context(tmp_path / UUID) == {
        "most_recent_created_at_ms": 1700000000001,
        "most_recent_ids": [ASSETS[0]["id"]],
    }
    assert any(log["level"] == "warning" and "could not be pushed" in log["message"] for log in sent_logs(api))


@pytest.fixture
def fast_retries():
    """Retry the pushes without waiting, for at most half a second."""
    with (
        patch("nozomi_networks.asset_connector.device_assets_sync.wait_exponential", return_value=wait_none()),
        patch.object(NozomiDeviceAssetSyncConnector, "PUSH_RETRY_MAX_DELAY", 0.5),
    ):
        yield


@pytest.mark.parametrize("status_code", [408, 429, 500, 503])
def test_run_retries_a_transient_error_answer(build_action, api, fast_retries, status_code):
    api.post(PUSH_URL, [{"status_code": status_code, "json": {}}, {"status_code": 200, "json": {}}])
    action = build_action()

    results = action.run(ARGUMENTS)

    assert results == {"fetched": 3, "pushed_batches": 3, "failed_batches": 0, "has_more": False}
    assert len(requests_to(api, PUSH_URL)) == 4
    assert action.error_message is None


def test_run_fails_after_retrying_a_lasting_transient_error(build_action, api, fast_retries, tmp_path):
    api.post(PUSH_URL, status_code=503, json={})
    action = build_action()

    results = action.run(ARGUMENTS)

    assert results == {"fetched": 1, "pushed_batches": 0, "failed_batches": 1, "has_more": False}
    assert len(requests_to(api, PUSH_URL)) > 1
    assert action.error_message == "A batch of assets could not be pushed to Sekoia.io"
    assert read_context(tmp_path / UUID) == {}


def test_run_reports_a_push_when_sekoia_is_unreachable(build_action, api, tmp_path):
    api.post(PUSH_URL, exc=requests.ConnectionError("connection refused"))

    with patch.object(NozomiDeviceAssetSyncConnector, "PUSH_RETRY_MAX_DELAY", 0):
        action = build_action()
        results = action.run(ARGUMENTS)

    assert results == {"fetched": 1, "pushed_batches": 0, "failed_batches": 1, "has_more": False}
    assert action.error_message == "A batch of assets could not be pushed to Sekoia.io"
    assert read_context(tmp_path / UUID) == {}
    assert any(log["level"] == "error" and "Unable to push a batch" in log["message"] for log in sent_logs(api))


def test_run_reports_the_failed_push_when_the_logs_endpoint_is_down(build_action, api, tmp_path):
    api.post(PUSH_URL, exc=requests.ConnectionError("connection refused"))
    api.post(LOGS_URL, status_code=503)

    # Don't wait between the SDK's retries of the logs sending
    with (
        patch.object(NozomiDeviceAssetSyncConnector, "PUSH_RETRY_MAX_DELAY", 0),
        patch.object(Trigger._send_logs_to_api.retry, "wait", wait_none()),
    ):
        action = build_action()
        results = action.run(ARGUMENTS)

    assert results == {"fetched": 1, "pushed_batches": 0, "failed_batches": 1, "has_more": False}
    assert action.error_message == "A batch of assets could not be pushed to Sekoia.io"
    assert read_context(tmp_path / UUID) == {}


def test_run_pushes_the_last_incomplete_batch(build_action, api, tmp_path):
    results = build_action().run({**ARGUMENTS, "batch_size": 2})

    assert results == {"fetched": 3, "pushed_batches": 2, "failed_batches": 0, "has_more": False}
    assert pushed_uids(api) == [asset["id"] for asset in ASSETS]
    assert read_context(tmp_path / UUID)["most_recent_created_at_ms"] == 1700000000003


@pytest.mark.parametrize("push_error", [requests.ConnectionError("connection reset"), None])
def test_run_stops_when_stopped_during_a_push(build_action, api, tmp_path, push_error):
    def stop_during_push(connector: NozomiDeviceAssetSyncConnector, *_: Any) -> None:
        connector.stop()
        if push_error:
            raise push_error
        # The SDK returns None when its retries gave up

    with patch.object(NozomiDeviceAssetSyncConnector, "post_assets_to_api", stop_during_push):
        action = build_action()
        results = action.run(ARGUMENTS)

    assert results == {"fetched": 1, "pushed_batches": 0, "failed_batches": 0, "has_more": False}
    assert action.error_message is None
    assert read_context(tmp_path / UUID) == {}


def test_run_sends_the_logs_to_the_production_url_without_base_url(build_action, api):
    build_action().run({**ARGUMENTS, "sekoia_base_url": ""})

    assert requests_to(api, LOGS_URL)
    assert len(requests_to(api, PUSH_URL)) == 3


def test_cycle_stops_between_two_nozomi_requests(api, tmp_path):
    module = NozomiModule()
    module.configuration = NozomiConfiguration(key_name="key-name", key_token="key-token", base_url=GUARDIAN_URL)
    connector = NozomiDeviceAssetSyncConnector(module=module, data_path=tmp_path)
    connector.stop()

    with pytest.raises(AssetConnectorStoppedError):
        connector.asset_fetch_cycle()

    assert not requests_to(api, QUERY_URL)


def test_client_checks_whether_to_stop_before_each_query(api):
    client = NozomiQueryClient("key-name", "key-token", GUARDIAN_URL, should_stop=lambda: True)

    with pytest.raises(NozomiQueryStoppedError):
        next(client.fetch_assets(None))

    assert not api.request_history


@pytest.mark.parametrize("verify_certificate", [True, False])
def test_client_follows_the_verify_certificate_option(tmp_path, verify_certificate):
    module = NozomiModule()
    module.configuration = NozomiConfiguration(
        key_name="key-name", key_token="key-token", base_url=GUARDIAN_URL, verify_certificate=verify_certificate
    )
    connector = NozomiDeviceAssetSyncConnector(module=module, data_path=tmp_path)

    assert connector.client._session.verify is verify_certificate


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


@pytest.mark.parametrize("content", ["", '{"run_id": "killed'])
def test_run_takes_an_unreadable_lock(build_action, api, tmp_path, content):
    (tmp_path / UUID).mkdir()
    (tmp_path / UUID / SynchronizeAssetsAction.LOCK_FILE).write_text(content)

    results = build_action().run(ARGUMENTS)

    assert results["fetched"] == 3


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


def retryable_answer(status_code: int, retry_after: str | None = None) -> RetryableStatusError:
    response = requests.Response()
    response.status_code = status_code
    if retry_after is not None:
        response.headers["Retry-After"] = retry_after
    return RetryableStatusError(f"HTTP {status_code}", response=response)


def run_retries(connector: NozomiDeviceAssetSyncConnector, errors: list[Exception]) -> list[float]:
    """Run `_retry` over attempts raising `errors` then succeeding, and return the waits asked."""
    waits: list[float] = []

    def record_wait(timeout: float) -> bool:
        waits.append(timeout)
        return False

    connector._stop_event.wait = record_wait  # type: ignore[method-assign,assignment]
    attempts = iter(errors)
    for attempt in connector._retry():
        with attempt:
            if error := next(attempts, None):
                raise error
    return waits


@pytest.mark.parametrize(
    "error, expected_wait",
    [
        (retryable_answer(429, retry_after="7"), 7),
        # A zero `Retry-After` still waits the exponential backoff
        (retryable_answer(429, retry_after="0"), 1),
        # No or invalid `Retry-After`: the exponential backoff
        (retryable_answer(503), 1),
        (retryable_answer(429, retry_after="soon"), 1),
        (requests.ConnectionError("connection reset"), 1),
    ],
)
def test_retry_waits_for_the_retry_after_of_the_answer(tmp_path, error, expected_wait):
    connector = NozomiDeviceAssetSyncConnector(module=NozomiModule(), data_path=tmp_path)

    assert run_retries(connector, [error]) == [expected_wait]


def test_retry_gives_up_when_the_retry_after_exceeds_the_time_left(tmp_path):
    connector = NozomiDeviceAssetSyncConnector(module=NozomiModule(), data_path=tmp_path)
    error = retryable_answer(429, retry_after=str(connector.PUSH_RETRY_MAX_DELAY + 1))

    with pytest.raises(RetryableStatusError):
        run_retries(connector, [error])


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, None),
        ("", None),
        ("12", 12.0),
        ("Wed, 02 Dec 2026 10:00:30 GMT", 30.0),
        # A date without time zone is read as UTC
        ("Wed, 02 Dec 2026 10:00:30 -0000", 30.0),
        # A date already past waits nothing
        ("Wed, 02 Dec 2026 09:59:00 GMT", 0.0),
        ("soon", None),
    ],
)
def test_retry_after_seconds(value, expected):
    now = datetime(2026, 12, 2, 10, 0, 0, tzinfo=UTC)

    assert retry_after_seconds(value, now=now) == expected
