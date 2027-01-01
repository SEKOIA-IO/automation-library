import os

import pytest
import requests_mock
from requests.exceptions import HTTPError

from crowdstrike_falcon.client import CrowdstrikeFalconClient


def test_list_streams():
    base_url = "https://my.fake.sekoia"
    client_id = "foo"
    client_secret = "bar"
    client = CrowdstrikeFalconClient(base_url, client_id, client_secret)

    with requests_mock.Mocker() as mock:
        mock.register_uri(
            "POST",
            f"{base_url}/oauth2/token",
            json={
                "access_token": "foo-token",
                "token_type": "bearer",
                "expires_in": 1799,
            },
        )

        mock.register_uri(
            "GET",
            "https://my.fake.sekoia/sensors/entities/datafeed/v2?appId=sio-00000",
            json={
                "errors": [],
                "meta": {
                    "query_time": 0.008346086,
                    "trace_id": "13787250-fc0f-49a6-9191-d809e30afdfb",
                    "pagination": {
                        "limit": 1,
                        "offset": 1,
                        "total": 2,
                    },
                },
                "resources": [{"dataFeedURL": "stream?q=1"}],
            },
        )

        mock.register_uri(
            "GET",
            "https://my.fake.sekoia/sensors/entities/datafeed/v2" "?appId=sio-00000&offset=1",
            json={
                "errors": [],
                "meta": {
                    "query_time": 0.008346086,
                    "trace_id": "13787250-fc0f-49a6-9191-d809e30afdfb",
                },
                "resources": [{"dataFeedURL": "stream?q=2"}],
            },
        )

        streams = client.list_streams("sio-00000")
        assert list(streams) == [
            {"dataFeedURL": "stream?q=1"},
            {"dataFeedURL": "stream?q=2"},
        ]


def test_list_streams_return_an_error():
    base_url = "https://my.fake.sekoia"
    client_id = "foo"
    client_secret = "bar"
    client = CrowdstrikeFalconClient(base_url, client_id, client_secret)

    with requests_mock.Mocker() as mock:
        mock.register_uri(
            "POST",
            f"{base_url}/oauth2/token",
            json={
                "access_token": "foo-token",
                "token_type": "bearer",
                "expires_in": 1799,
            },
        )

        mock.register_uri(
            "GET",
            "https://my.fake.sekoia/sensors/entities/datafeed/v2?appId=sio-00000",
            json={
                "errors": [{"code": 404, "message": "stream2 - Resource Not Found"}],
                "meta": {
                    "query_time": 0.008346086,
                    "trace_id": "13787250-fc0f-49a6-9191-d809e30afdfb",
                    "pagination": {
                        "limit": 100,
                        "offset": "1658342945857000000:3867296750",
                    },
                },
                "resources": [{"dataFeedURL": "stream?q=1"}],
            },
        )

        with pytest.raises(HTTPError):
            list(client.list_streams("sio-00000"))


def test_list_streams_empty():
    base_url = "https://my.fake.sekoia"
    client_id = "foo"
    client_secret = "bar"
    client = CrowdstrikeFalconClient(base_url, client_id, client_secret)

    with requests_mock.Mocker() as mock:
        mock.register_uri(
            "POST",
            f"{base_url}/oauth2/token",
            json={
                "access_token": "foo-token",
                "token_type": "bearer",
                "expires_in": 1799,
            },
        )

        mock.register_uri(
            "GET",
            "https://my.fake.sekoia/sensors/entities/datafeed/v2?appId=sio-00000",
            json={
                "errors": [],
                "meta": {
                    "query_time": 0.008346086,
                    "trace_id": "13787250-fc0f-49a6-9191-d809e30afdfb",
                },
                "resources": None,
            },
        )

        streams = client.list_streams("sio-00000")
        assert list(streams) == []


@pytest.mark.skipif(
    "{'CROWDSTRIKE_CLIENT_ID', 'CROWDSTRIKE_CLIENT_SECRET', 'CROWDSTRIKE_BASE_URL'}"
    ".issubset(os.environ.keys()) == False"
)
def test_list_streams_integration():
    client = CrowdstrikeFalconClient(
        os.environ["CROWDSTRIKE_BASE_URL"],
        os.environ["CROWDSTRIKE_CLIENT_ID"],
        os.environ["CROWDSTRIKE_CLIENT_SECRET"],
    )
    streams = client.list_streams("sio-integration-{time.time()}")
    assert len(list(streams)) > 0


def test_find_indicators():
    base_url = "https://my.fake.sekoia"
    client_id = "foo"
    client_secret = "bar"
    client = CrowdstrikeFalconClient(base_url, client_id, client_secret)

    with requests_mock.Mocker() as mock:
        mock.register_uri(
            "POST",
            f"{base_url}/oauth2/token",
            json={
                "access_token": "foo-token",
                "token_type": "bearer",
                "expires_in": 1799,
            },
        )

        mock.register_uri(
            "GET",
            "https://my.fake.sekoia/iocs/queries/indicators/v1?filter=source%3ASekoia.io",
            json={
                "errors": [],
                "meta": {
                    "query_time": 0.008346086,
                    "trace_id": "56d6393d-91c9-4df1-9767-9498c013e620",
                    "pagination": {
                        "limit": 100,
                        "total": 1,
                        "offset": "1658342945857000000:3867296750",
                        "after": "ZDI2ZWMxZmUtODg2NS00MWUzLWJiMWItZDQxMzU3NGI3ZmFh",
                    },
                },
                "resources": ["519b7236-8ed2-4c63-b5c4-0f72dc3f187e"],
            },
        )

        mock.register_uri(
            "GET",
            "https://my.fake.sekoia/iocs/queries/indicators/v1"
            "?filter=source%3ASekoia.io&after=ZDI2ZWMxZmUtODg2NS00MWUzLWJiMWItZDQxMzU3NGI3ZmFh",
            json={
                "errors": [],
                "meta": {
                    "query_time": 0.008346086,
                    "trace_id": "13787250-fc0f-49a6-9191-d809e30afdfb",
                },
                "resources": ["f6d85700-1b5b-450f-8df1-a8317fe7f137"],
            },
        )

        indicators = client.find_indicators(fql_filter=f"source:Sekoia.io")
        assert list(indicators) == ["519b7236-8ed2-4c63-b5c4-0f72dc3f187e", "f6d85700-1b5b-450f-8df1-a8317fe7f137"]


def test_request_endpoint_forbidden_reports_the_api_error_message():
    base_url = "https://my.fake.sekoia"
    client = CrowdstrikeFalconClient(base_url, "foo", "bar")

    with requests_mock.Mocker() as mock:
        mock.register_uri(
            "POST",
            f"{base_url}/oauth2/token",
            json={
                "access_token": "foo-token",
                "token_type": "bearer",
                "expires_in": 1799,
            },
        )

        mock.register_uri(
            "GET",
            f"{base_url}/devices/entities/host-groups/v1?ids=group1",
            status_code=403,
            json={
                "errors": [{"code": 403, "message": "access denied, authorization failed"}],
                "meta": {"trace_id": "13787250-fc0f-49a6-9191-d809e30afdfb"},
                "resources": [],
            },
        )

        with pytest.raises(HTTPError) as exc_info:
            list(client.get_host_groups(["group1"]))

        message = str(exc_info.value)
        assert "403" in message
        assert "access denied, authorization failed" in message


def test_request_endpoint_forbidden_without_a_json_body():
    base_url = "https://my.fake.sekoia"
    client = CrowdstrikeFalconClient(base_url, "foo", "bar")

    with requests_mock.Mocker() as mock:
        mock.register_uri(
            "POST",
            f"{base_url}/oauth2/token",
            json={
                "access_token": "foo-token",
                "token_type": "bearer",
                "expires_in": 1799,
            },
        )

        mock.register_uri(
            "GET",
            f"{base_url}/devices/entities/host-groups/v1?ids=group1",
            status_code=403,
            text="Forbidden",
        )

        with pytest.raises(HTTPError) as exc_info:
            list(client.get_host_groups(["group1"]))

        assert "403" in str(exc_info.value)


def test_list_devices_uuids_follows_the_scroll_token_past_the_offset_cap():
    """devices/v1 refuses limit + offset above 10 000, devices-scroll uses a token."""
    base_url = "https://my.fake.sekoia"
    client = CrowdstrikeFalconClient(base_url, "foo", "bar")

    with requests_mock.Mocker() as mock:
        mock.register_uri(
            "POST", f"{base_url}/oauth2/token", json={"access_token": "t", "token_type": "bearer", "expires_in": 1799}
        )

        mock.register_uri(
            "GET",
            f"{base_url}/devices/queries/devices-scroll/v1?limit=2&sort=first_seen.desc",
            json={
                "errors": [],
                "meta": {"pagination": {"limit": 2, "total": 3, "offset": "scroll-token-1"}},
                "resources": ["u1", "u2"],
            },
        )
        mock.register_uri(
            "GET",
            f"{base_url}/devices/queries/devices-scroll/v1" "?limit=2&sort=first_seen.desc&offset=scroll-token-1",
            json={
                "errors": [],
                "meta": {"pagination": {"limit": 2, "total": 3, "offset": ""}},
                "resources": ["u3"],
            },
        )

        assert list(client.list_devices_uuids(limit=2, sort="first_seen.desc")) == ["u1", "u2", "u3"]


def test_list_devices_uuids_stops_on_a_repeated_scroll_token():
    base_url = "https://my.fake.sekoia"
    client = CrowdstrikeFalconClient(base_url, "foo", "bar")

    with requests_mock.Mocker() as mock:
        mock.register_uri(
            "POST", f"{base_url}/oauth2/token", json={"access_token": "t", "token_type": "bearer", "expires_in": 1799}
        )
        mock.register_uri(
            "GET",
            f"{base_url}/devices/queries/devices-scroll/v1",
            json={
                "errors": [],
                "meta": {"pagination": {"limit": 1, "total": 9, "offset": "stuck"}},
                "resources": ["u1"],
            },
        )

        # The stuck page is dropped, not replayed
        assert list(client.list_devices_uuids(limit=1, sort="first_seen.desc")) == ["u1"]


GRAPHQL_URL = "https://my.fake.sekoia/identity-protection/combined/graphql/v1"
GRAPHQL_QUERY = "{ entities(first: 2 {cursor}) { nodes { primaryDisplayName } pageInfo { hasNextPage endCursor } } }"


def graphql_page(names, end_cursor=None):
    return {
        "data": {
            "entities": {
                "nodes": [{"primaryDisplayName": name} for name in names],
                "pageInfo": {"hasNextPage": end_cursor is not None, "endCursor": end_cursor},
            }
        }
    }


def test_request_graphql_endpoint_follows_the_cursor():
    client = CrowdstrikeFalconClient("https://my.fake.sekoia", "foo", "bar")

    with requests_mock.Mocker() as mock:
        mock.post(
            "https://my.fake.sekoia/oauth2/token",
            json={"access_token": "foo-token", "token_type": "bearer", "expires_in": 1799},
        )
        mock.post(
            GRAPHQL_URL,
            [{"json": graphql_page(["alice", "bob"], end_cursor="cursor-1")}, {"json": graphql_page(["carol"])}],
        )

        nodes = list(
            client.request_graphql_endpoint(
                "identity-protection/combined/graphql/v1", GRAPHQL_QUERY, data_path=["entities", "nodes"]
            )
        )

        queries = [request.json()["query"] for request in mock.request_history if request.url == GRAPHQL_URL]

    assert [node["primaryDisplayName"] for node in nodes] == ["alice", "bob", "carol"]
    assert queries == [
        GRAPHQL_QUERY.replace("{cursor}", ""),
        GRAPHQL_QUERY.replace("{cursor}", 'after: "cursor-1"'),
    ]


def test_request_graphql_endpoint_raises_the_graphql_errors():
    client = CrowdstrikeFalconClient("https://my.fake.sekoia", "foo", "bar")

    with requests_mock.Mocker() as mock:
        mock.post(
            "https://my.fake.sekoia/oauth2/token",
            json={"access_token": "foo-token", "token_type": "bearer", "expires_in": 1799},
        )
        mock.post(GRAPHQL_URL, json={"errors": [{"message": "field not found"}, {"code": 42}]})

        with pytest.raises(HTTPError, match="GraphQL errors: field not found"):
            list(
                client.request_graphql_endpoint(
                    "identity-protection/combined/graphql/v1", GRAPHQL_QUERY, data_path=["entities", "nodes"]
                )
            )
