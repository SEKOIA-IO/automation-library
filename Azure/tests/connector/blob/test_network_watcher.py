"""Tests related to connector."""

from datetime import datetime, timedelta, timezone
from gzip import GzipFile
from tempfile import NamedTemporaryFile
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import aiofiles
import meteorjson
import pytest
from azure.storage.blob import BlobProperties
from sekoia_automation.module import Module

from connectors.blob import AzureBlobConnectorConfig
from connectors.blob.azure_network_watcher import AzureNetworkWatcherConnector
from tests.connector.blob import collect

MAC_ADDRESS = "000D3AF87856"
OTHER_MAC_ADDRESS = "000D3AF87857"
OPERATION_NAME = "NetworkSecurityGroupFlowEvents"
RESOURCE_ID = "/SUBSCRIPTIONS/SUB/RESOURCEGROUPS/RG/PROVIDERS/MICROSOFT.NETWORK/NETWORKSECURITYGROUPS/TEST-NSG"

ALLOW_OUT_RULE = "DefaultRule_AllowInternetOutBound"
ALLOW_OUT_TUPLE_1 = "1695023147,10.0.0.4,1.2.3.4,44931,443,T,O,A,B,,,,"
ALLOW_OUT_TUPLE_2 = "1695023150,10.0.0.4,1.2.3.4,44931,443,T,O,A,E,12,1500,10,9000"
DENY_IN_RULE = "DefaultRule_DenyAllInBound"
DENY_IN_TUPLE_1 = "1695023164,5.6.7.8,10.0.0.4,51234,22,T,I,D,B,,,,"
DENY_IN_TUPLE_2 = "1695023170,5.6.7.9,10.0.0.5,51235,3389,T,I,D,B,,,,"

# 2 rules x 2 flow tuples. The tuples of the second rule are spread over 2 MAC addresses.
TWO_RULES_FLOWS: list[dict[str, Any]] = [
    {
        "rule": ALLOW_OUT_RULE,
        "flows": [{"mac": MAC_ADDRESS, "flowTuples": [ALLOW_OUT_TUPLE_1, ALLOW_OUT_TUPLE_2]}],
    },
    {
        "rule": DENY_IN_RULE,
        "flows": [
            {"mac": MAC_ADDRESS, "flowTuples": [DENY_IN_TUPLE_1]},
            {"mac": OTHER_MAC_ADDRESS, "flowTuples": [DENY_IN_TUPLE_2]},
        ],
    },
]


def build_record(time: str, flows: list[dict[str, Any]]) -> dict[str, Any]:
    """Build a Network Security Group flow log record (version 2) holding the given rule flows."""
    return {
        "time": time,
        "systemId": "systemId",
        "macAddress": MAC_ADDRESS,
        "category": "NetworkSecurityGroupFlowEvent",
        "resourceId": RESOURCE_ID,
        "operationName": OPERATION_NAME,
        "properties": {"Version": 2, "flows": flows},
    }


def expected_event(time: str, rule: str, flow_tuple: str, mac_address: str = MAC_ADDRESS) -> dict[str, Any]:
    """Build the event expected for one flow tuple of a record built with `build_record`."""
    return {
        "macAddress": mac_address,
        "operationName": OPERATION_NAME,
        "resourceId": RESOURCE_ID,
        "time": time,
        "rule": rule,
        "flow.0": flow_tuple,
    }


def expected_two_rules_events(time: str) -> list[dict[str, Any]]:
    """Events expected for a record holding `TWO_RULES_FLOWS`: one per flow tuple."""
    return [
        expected_event(time, ALLOW_OUT_RULE, ALLOW_OUT_TUPLE_1),
        expected_event(time, ALLOW_OUT_RULE, ALLOW_OUT_TUPLE_2),
        expected_event(time, DENY_IN_RULE, DENY_IN_TUPLE_1),
        expected_event(time, DENY_IN_RULE, DENY_IN_TUPLE_2, OTHER_MAC_ADDRESS),
    ]


@pytest.fixture
def record_time() -> str:
    # Within the last hour, so the record is not dropped by the time filter of the connector
    return datetime.now(timezone.utc).isoformat()


@pytest.fixture
def network_watcher_blob(record_time: str) -> bytes:
    """Blob content with one record holding 2 rules x 2 flow tuples."""
    return meteorjson.dumps({"records": [build_record(record_time, TWO_RULES_FLOWS)]})


@pytest.fixture
def connector(symphony_storage, container_name, account_name, account_key, session_faker, mock_push_data_to_intakes):
    module = Module()

    config = AzureBlobConnectorConfig(
        intake_key=session_faker.word(),
        container_name=container_name,
        account_name=account_name,
        account_key=account_key,
    )

    trigger = AzureNetworkWatcherConnector(
        module=module,
        data_path=symphony_storage,
    )

    # Mock the log function of trigger that requires network access to the api for reporting
    trigger.log = MagicMock()
    trigger.log_exception = MagicMock()

    trigger.push_data_to_intakes = mock_push_data_to_intakes

    trigger.configuration = config

    return trigger


@pytest.mark.asyncio
async def test_network_watcher_last_event_date(connector):
    """
    Test `last_event_date`.

    Args:
        connector: AzureNetworkWatcherConnector
    """
    with connector.context as cache:
        cache["last_event_date"] = None

    current_date = datetime.now(timezone.utc).replace(microsecond=0)
    one_hour_ago = current_date - timedelta(hours=1)

    assert connector.last_event_date == one_hour_ago

    with connector.context as cache:
        cache["last_event_date"] = current_date.isoformat()

    assert connector.last_event_date == current_date

    with connector.context as cache:
        cache["last_event_date"] = (one_hour_ago - timedelta(minutes=20)).isoformat()

    assert connector.last_event_date == one_hour_ago


@pytest.mark.asyncio
async def test_network_watcher_filter_blob_data_one_event_per_flow_tuple(
    connector: AzureNetworkWatcherConnector, record_time: str, network_watcher_blob: bytes
):
    """
    A record with 2 rules x 2 flow tuples gives 4 events, one per flow tuple, each with its own rule.

    Args:
        connector: AzureNetworkWatcherConnector
        record_time: str
        network_watcher_blob: bytes
    """
    events = [meteorjson.loads(event) for event in connector.filter_blob_data(network_watcher_blob.decode("utf-8"))]

    assert len(events) == 4
    assert events == expected_two_rules_events(record_time)


@pytest.mark.asyncio
async def test_network_watcher_filter_blob_data_skips_records_without_flow_tuple(
    connector: AzureNetworkWatcherConnector, record_time: str
):
    """
    A record without flow tuple gives no event.

    Args:
        connector: AzureNetworkWatcherConnector
        record_time: str
    """
    ssh_tuple = "1695023180,5.6.7.8,10.0.0.4,51240,22,T,I,A,B,,,,"
    data = {
        "records": [
            build_record(record_time, []),
            build_record(record_time, [{"rule": DENY_IN_RULE, "flows": []}]),
            build_record(record_time, [{"rule": DENY_IN_RULE, "flows": [{"mac": MAC_ADDRESS, "flowTuples": []}]}]),
            build_record(
                record_time,
                [{"rule": "UserRule_AllowSsh", "flows": [{"mac": MAC_ADDRESS, "flowTuples": [ssh_tuple]}]}],
            ),
        ]
    }

    events = [meteorjson.loads(event) for event in connector.filter_blob_data(meteorjson.dumps(data).decode("utf-8"))]

    assert events == [expected_event(record_time, "UserRule_AllowSsh", ssh_tuple)]


@pytest.mark.asyncio
async def test_network_watcher_filter_blob_data_mac_address_of_the_flow(
    connector: AzureNetworkWatcherConnector, record_time: str
):
    """
    Each event carries the MAC address of the network interface of its flow, or the one of the record if the flow
    has none.

    Args:
        connector: AzureNetworkWatcherConnector
        record_time: str
    """
    data = {
        "records": [
            build_record(
                record_time,
                [
                    {
                        "rule": DENY_IN_RULE,
                        "flows": [
                            {"mac": OTHER_MAC_ADDRESS, "flowTuples": [DENY_IN_TUPLE_1]},
                            {"flowTuples": [DENY_IN_TUPLE_2]},
                        ],
                    }
                ],
            )
        ]
    }

    events = [meteorjson.loads(event) for event in connector.filter_blob_data(meteorjson.dumps(data).decode("utf-8"))]

    assert events == [
        expected_event(record_time, DENY_IN_RULE, DENY_IN_TUPLE_1, OTHER_MAC_ADDRESS),
        expected_event(record_time, DENY_IN_RULE, DENY_IN_TUPLE_2, MAC_ADDRESS),
    ]


@pytest.mark.asyncio
async def test_network_watcher_get_network_watcher_data_1(
    connector: AzureNetworkWatcherConnector, session_faker, record_time, network_watcher_blob
):
    """
    Test AzureNetworkWatcherConnector get events.

    Args:
        connector: AzureNetworkWatcherConnector
        session_faker: Faker
        record_time: str
        network_watcher_blob: bytes
    """
    current_date = datetime.now(timezone.utc).replace(microsecond=0)

    # Try to put last event date higher to be 1 day ahead of the log file date
    with connector.context as cache:
        cache["last_event_date"] = (current_date - timedelta(days=1)).isoformat()

    azure_blob_storage_wrapper = MagicMock()

    properties = BlobProperties()
    properties.last_modified = current_date
    properties.name = session_faker.word()

    expected_blobs = [properties]

    mock_list_blobs = MagicMock()
    mock_list_blobs.__aiter__.return_value = expected_blobs

    azure_blob_storage_wrapper.list_blobs.return_value = mock_list_blobs

    download_blob_result = AsyncMock()
    download_blob_result.return_value = (None, network_watcher_blob)

    azure_blob_storage_wrapper.download_blob = download_blob_result

    connector._azure_blob_storage_wrapper = azure_blob_storage_wrapper

    result = await collect(connector)

    assert [meteorjson.loads(event) for event in result] == expected_two_rules_events(record_time)


@pytest.mark.asyncio
async def test_network_watcher_get_network_watcher_data_2(
    connector: AzureNetworkWatcherConnector, session_faker, symphony_storage, record_time, network_watcher_blob
):
    """
    Test AzureNetworkWatcherConnector get events.

    Args:
        connector: AzureNetworkWatcherConnector
        session_faker: Faker
        symphony_storage: str
        record_time: str
        network_watcher_blob: bytes
    """
    current_date = datetime.now(timezone.utc).replace(microsecond=0)

    # Try to put last event date higher to be 1 day ahead of the log file date
    with connector.context as cache:
        cache["last_event_date"] = (current_date - timedelta(days=1)).isoformat()

    async with aiofiles.tempfile.NamedTemporaryFile("wb", delete=False, dir="") as file:
        file_name = str(file.name)
        await file.write(network_watcher_blob)

    azure_blob_storage_wrapper = MagicMock()

    properties = BlobProperties()
    properties.last_modified = current_date
    properties.name = session_faker.word()

    expected_blobs = [properties]

    mock_list_blobs = MagicMock()
    mock_list_blobs.__aiter__.return_value = expected_blobs

    azure_blob_storage_wrapper.list_blobs.return_value = mock_list_blobs

    download_blob_result = AsyncMock()
    download_blob_result.return_value = (file_name, None)

    azure_blob_storage_wrapper.download_blob = download_blob_result

    connector._azure_blob_storage_wrapper = azure_blob_storage_wrapper

    result = await collect(connector)

    assert [meteorjson.loads(event) for event in result] == expected_two_rules_events(record_time)


@pytest.mark.asyncio
async def test_network_watcher_get_network_watcher_data_3(
    connector: AzureNetworkWatcherConnector, session_faker, symphony_storage, record_time, network_watcher_blob
):
    """
    Test AzureNetworkWatcherConnector get events.

    Args:
        connector: AzureNetworkWatcherConnector
        session_faker: Faker
        symphony_storage: str
        record_time: str
        network_watcher_blob: bytes
    """
    current_date = datetime.now(timezone.utc).replace(microsecond=0)

    # Try to put last event date higher to be 1 day ahead of the log file date
    with connector.context as cache:
        cache["last_event_date"] = (current_date - timedelta(days=1)).isoformat()

    with NamedTemporaryFile("wb", delete=False, dir="") as file, GzipFile(fileobj=file, mode="w+") as gfile:
        file_name = str(file.name)
        gfile.write(network_watcher_blob)

    azure_blob_storage_wrapper = MagicMock()

    properties = BlobProperties()
    properties.last_modified = current_date
    properties.name = session_faker.word()

    expected_blobs = [properties]

    mock_list_blobs = MagicMock()
    mock_list_blobs.__aiter__.return_value = expected_blobs

    azure_blob_storage_wrapper.list_blobs.return_value = mock_list_blobs

    download_blob_result = AsyncMock()
    download_blob_result.return_value = (file_name, None)

    azure_blob_storage_wrapper.download_blob = download_blob_result

    connector._azure_blob_storage_wrapper = azure_blob_storage_wrapper

    result = await collect(connector)

    assert [meteorjson.loads(event) for event in result] == expected_two_rules_events(record_time)
