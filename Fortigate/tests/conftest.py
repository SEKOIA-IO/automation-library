import pytest

API_KEYS = ["secret-api-key-of-firewall-1", "secret-api-key-of-firewall-2"]

FIREWALLS = [
    {"api_key": API_KEYS[0], "base_ip": "31.70.249.199", "base_port": "4443"},
    {"api_key": API_KEYS[1], "base_ip": "31.70.249.200", "base_port": "443", "vdom": "DCI"},
]


def firewall_url(firewall: dict, path: str) -> str:
    return f"https://{firewall['base_ip']}:{firewall['base_port']}/api/v2/cmdb/{path}"


@pytest.fixture
def module_configuration() -> dict:
    return {"firewalls": [dict(firewall) for firewall in FIREWALLS]}
