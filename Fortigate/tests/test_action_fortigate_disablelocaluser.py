import pytest
import requests_mock

from fortigate.action_fortigate_disable_local_user import FortigateDisableLocalUserAction
from tests.conftest import FIREWALLS, firewall_url

REQUEST_RETURN = {
    "http_method": "PUT",
    "revision": "9160554b516a09becf109e1037d0845b",
    "mkey": "test3",
    "status": "success",
    "http_status": 200,
    "vdom": "root",
    "path": "user",
    "name": "local",
    "serial": "FGVM1VTM19001555",
    "version": "v7.4.9",
    "build": 2829,
    "action": "",
    "revision_changed": True,
    "old_revision": "49eabda84a2652d2f4870df9028467d8",
}


@pytest.mark.parametrize(
    "name,encoded_name",
    [
        pytest.param("test", "test", id="simple_name"),
        pytest.param("sekoïa", "seko%C3%AFa", id="non_ascii_name"),
        pytest.param("team/john doe", "team%2Fjohn%20doe", id="name_with_a_slash"),
    ],
)
def test_fortigate_disable_local_user(module_configuration, name, encoded_name):
    action = FortigateDisableLocalUserAction()
    action.module.configuration = module_configuration

    with requests_mock.Mocker() as mock:
        for firewall in FIREWALLS:
            mock.put(firewall_url(firewall, f"user/local/{encoded_name}"), json=REQUEST_RETURN)

        results = action.run({"name": name})

    assert [request.url for request in mock.request_history] == [
        f"https://31.70.249.199:4443/api/v2/cmdb/user/local/{encoded_name}?vdom=root",
        f"https://31.70.249.200:443/api/v2/cmdb/user/local/{encoded_name}?vdom=DCI",
    ]
    for request in mock.request_history:
        assert request.method == "PUT"
        assert request.json() == {"json": {"status": "disable"}}

    assert results["name"] == name
    assert [firewall["success"] for firewall in results["firewalls"]] == [True, True]
    assert action.error_message is None
