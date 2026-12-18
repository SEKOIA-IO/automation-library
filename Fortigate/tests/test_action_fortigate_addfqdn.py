import requests_mock

from fortigate.action_fortigate_add_fqdn import FortigateAddFQDNAction
from tests.conftest import FIREWALLS, firewall_url


def test_fortigate_set_fqdn(module_configuration):
    action = FortigateAddFQDNAction()
    action.module.configuration = module_configuration
    address = {
        "type": "fqdn",
        "name": "test4",
        "fqdn": "example.com",
        "associated-interface": "",
        "comment": "",
    }

    with requests_mock.Mocker() as mock:
        for firewall in FIREWALLS:
            mock.post(firewall_url(firewall, "firewall/address/"), json={"status": "success", "http_status": 200})

        results = action.run({"name": "test4", "fqdn": "example.com"})

    assert [request.url for request in mock.request_history] == [
        "https://31.70.249.199:4443/api/v2/cmdb/firewall/address/?vdom=root",
        "https://31.70.249.200:443/api/v2/cmdb/firewall/address/?vdom=DCI",
    ]
    for request in mock.request_history:
        assert request.method == "POST"
        assert request.json() == {"json": address}

    # the address object is still returned, as before the per-firewall outcomes
    assert results["json"] == address
    assert [firewall["success"] for firewall in results["firewalls"]] == [True, True]
    assert action.error_message is None
