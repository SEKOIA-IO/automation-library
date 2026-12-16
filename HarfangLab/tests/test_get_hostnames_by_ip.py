# tests/test_get_hostnames_by_ip.py

# coding: utf-8

# natives
import requests_mock

# internals
from harfanglab.get_hostnames_by_ip_action import GetHostnamesByIP

# third parties
from harfanglab.models import HostnameEntry, HostnamesResult


def test_get_hostnames_by_ip():
    instance_url = "https://test.hurukau.io"
    api_token = "11111111111111111111111111111111"

    action = GetHostnamesByIP()
    action.module.configuration = {"url": instance_url, "api_token": api_token}

    target_ip = "192.168.1.1"

    with requests_mock.Mocker() as mock:
        mocked_response = [
            {
                "hostname": "test-host",
                "ipaddress": target_ip,
                "lastseen": "2023-07-04T12:00:00Z",
                "ostype": "Windows",
                "status": "active",
            },
            {
                "hostname": "test-host-2",
                "ipaddress": target_ip,
                "lastseen": "2023-07-05T12:00:00Z",
                "ostype": "Linux",
                "status": "inactive",
            },
        ]
        mock.get(
            f"{instance_url}/api/data/endpoint/Agent/",
            json=mocked_response,
            headers={"Authorization": f"Token {api_token}"},
        )

        # Test with get_only_last_seen = False
        res = action.run({"target_ip": target_ip, "get_only_last_seen": False})
        expected_result = HostnamesResult(
            hostnames=[
                HostnameEntry(
                    hostname="test-host",
                    ipaddress=target_ip,
                    lastseen="2023-07-04T12:00:00Z",
                    ostype="Windows",
                    status="active",
                ),
                HostnameEntry(
                    hostname="test-host-2",
                    ipaddress=target_ip,
                    lastseen="2023-07-05T12:00:00Z",
                    ostype="Linux",
                    status="inactive",
                ),
            ]
        ).model_dump()
        assert res == expected_result

        # Test with get_only_last_seen = True
        res = action.run({"target_ip": target_ip, "get_only_last_seen": True})
        expected_result = HostnamesResult(
            hostnames=[
                HostnameEntry(
                    hostname="test-host-2",
                    ipaddress=target_ip,
                    lastseen="2023-07-05T12:00:00Z",
                    ostype="Linux",
                    status="inactive",
                )
            ]
        ).model_dump()
        assert res == expected_result


def test_get_hostnames_by_ip_no_result():
    instance_url = "https://test.hurukau.io"
    api_token = "11111111111111111111111111111111"

    action = GetHostnamesByIP()
    action.module.configuration = {"url": instance_url, "api_token": api_token}

    target_ip = "10.0.0.42"

    with requests_mock.Mocker() as mock:
        mock.get(
            f"{instance_url}/api/data/endpoint/Agent/",
            json={"count": 0, "results": []},
            headers={"Authorization": f"Token {api_token}"},
        )

        # No agent matches the IP: the action must return an empty list, not fail
        res = action.run({"target_ip": "10.0.0.42", "get_only_last_seen": True})
        assert res == {"hostnames": []}

        res = action.run({"target_ip": target_ip, "get_only_last_seen": False})
        assert res == {"hostnames": []}


def test_get_hostnames_by_ip_missing_results_key():
    instance_url = "https://test.hurukau.io"
    api_token = "11111111111111111111111111111111"

    action = GetHostnamesByIP()
    action.module.configuration = {"url": instance_url, "api_token": api_token}

    with requests_mock.Mocker() as mock:
        mock.get(
            f"{instance_url}/api/data/endpoint/Agent/",
            json={"count": 0},
            headers={"Authorization": f"Token {api_token}"},
        )

        res = action.run({"target_ip": "10.0.0.42", "get_only_last_seen": True})
        assert res == {"hostnames": []}
