import requests_mock

from fortigate.action_fortigate_add_ip_address import FortigateAddIPAction
from tests.conftest import FIREWALLS, firewall_url

REQUEST_RETURN = {
    "http_method": "POST",
    "revision": "105.0.171.5368212845352996165.1616569757",
    "mkey": "test3",
    "status": "success",
    "http_status": 200,
    "vdom": "root",
    "path": "firewall",
    "name": "address",
    "serial": "FGT40FTK20043139",
    "version": "v6.0.6",
    "build": 6478,
}


def test_fortigate_set_ip_address(module_configuration):
    action = FortigateAddIPAction()
    action.module.configuration = module_configuration
    address = {
        "type": "ipmask",
        "name": "test3",
        "subnet": "192.168.1.13/32",
        "associated-interface": "port1",
        "comment": "blocked by a playbook",
    }

    with requests_mock.Mocker() as mock:
        for firewall in FIREWALLS:
            mock.post(firewall_url(firewall, "firewall/address/"), json=REQUEST_RETURN)

        results = action.run(
            {
                "name": "test3",
                "ip": "192.168.1.13",
                "associated_interface": "port1",
                "comment": "blocked by a playbook",
            }
        )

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
