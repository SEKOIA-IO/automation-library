import json
from pathlib import Path

import pytest
from sekoia_automation.module import Module

from holm_security.asset_connector.device_assets import HolmSecurityDeviceAssetConnector
from holm_security.asset_connector.vulnerability_assets import HolmSecurityVulnerabilityAssetConnector

MODULE_DIR = Path(__file__).parents[2]


@pytest.mark.parametrize(
    "descriptor, connector_class",
    [
        ("connector_holm_security_device_assets.json", HolmSecurityDeviceAssetConnector),
        ("connector_holm_security_vulnerability_assets.json", HolmSecurityVulnerabilityAssetConnector),
    ],
)
def test_batch_pushes_are_paced_by_default(symphony_storage, monkeypatch, descriptor, connector_class):
    monkeypatch.delenv("ASSET_CONNECTOR_BATCH_PUSH_INTERVAL", raising=False)
    arguments = json.loads((MODULE_DIR / descriptor).read_text())["arguments"]
    default = arguments["properties"]["batch_push_interval"]["default"]
    assert "batch_push_interval" in arguments["internal"]

    module = Module()
    module.configuration = {"base_url": "https://holm.example.com", "api_token": "fake_api_token"}
    connector = connector_class(module=module, data_path=symphony_storage)
    connector.configuration = {
        "sekoia_base_url": "https://sekoia.io",
        "sekoia_api_key": "fake_sekoia_api_key",
        "frequency": 86400,
        "batch_push_interval": default,
    }

    assert default > 0
    assert connector.batch_push_interval == default
