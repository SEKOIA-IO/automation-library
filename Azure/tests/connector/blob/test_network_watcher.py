"""Tests related to connector."""

import gzip
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import meteorjson
import pytest
from sekoia_automation.module import Module

from connectors.blob import AzureBlobConnectorConfig, azure_blob
from connectors.blob.azure_network_watcher import AzureNetworkWatcherConnector
from connectors.blob.json_records import record_checksum
from tests.connector.blob import collect
from tests.connector.blob.test_azure_blob import FakeBlobStorage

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


@pytest.fixture
def storage(connector) -> FakeBlobStorage:
    fake_storage = FakeBlobStorage()
    connector._azure_blob_storage_wrapper = fake_storage

    with connector.context as cache:
        cache["last_event_date"] = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()

    return fake_storage


BLOB = (
    "resourceId=/SUBSCRIPTIONS/S/RESOURCEGROUPS/RG/PROVIDERS/MICROSOFT.NETWORK/NETWORKSECURITYGROUPS/NSG"
    "/y=2026/m=12/d=18/h=10/m=00/macAddress=M/PT1H.json"
)


def tuple_record(index: int, time: datetime | None = None, tuples: int = 1) -> dict[str, Any]:
    """A record whose flow tuples are named `<index>-<number>`."""
    return build_record(
        (time or datetime.now(timezone.utc)).isoformat(),
        [
            {
                "rule": ALLOW_OUT_RULE,
                "flows": [{"mac": MAC_ADDRESS, "flowTuples": [f"{index}-{n}" for n in range(tuples)]}],
            }
        ],
    )


def document(*records: Any) -> bytes:
    return meteorjson.dumps({"records": list(records)})


def flow_tuples(events: list[str]) -> list[str]:
    return [meteorjson.loads(event)["flow.0"] for event in events]


def pushed_events(connector) -> list[str]:
    return [event for call in connector.push_data_to_intakes.call_args_list for event in call.kwargs["events"]]


def logs(connector, level: str) -> list[str]:
    return [call.kwargs["message"] for call in connector.log.call_args_list if call.kwargs.get("level") == level]


@pytest.mark.asyncio
async def test_network_watcher_get_network_watcher_data_1(
    connector: AzureNetworkWatcherConnector, storage, record_time, network_watcher_blob
):
    """A blob is forwarded, one event per flow tuple."""
    storage.write(BLOB, network_watcher_blob)

    result = await collect(connector)

    assert [meteorjson.loads(event) for event in result] == expected_two_rules_events(record_time)


@pytest.mark.asyncio
async def test_network_watcher_get_network_watcher_data_2(
    connector: AzureNetworkWatcherConnector, storage, record_time, network_watcher_blob, monkeypatch
):
    """A blob larger than a chunk is downloaded by several ranges."""
    monkeypatch.setattr(azure_blob, "READ_CHUNK_SIZE", 100)
    storage.write(BLOB, network_watcher_blob)

    result = await collect(connector)

    assert [meteorjson.loads(event) for event in result] == expected_two_rules_events(record_time)
    assert len(storage.downloads) > 1
    assert all(length <= 100 for _, _, length in storage.downloads)


@pytest.mark.asyncio
async def test_network_watcher_get_network_watcher_data_3(
    connector: AzureNetworkWatcherConnector, storage, record_time, network_watcher_blob
):
    """A gzip blob is decompressed."""
    storage.write(BLOB + ".gz", gzip.compress(network_watcher_blob))

    result = await collect(connector)

    assert [meteorjson.loads(event) for event in result] == expected_two_rules_events(record_time)


@pytest.mark.asyncio
async def test_network_watcher_records_added_over_cycles_are_forwarded_once(
    connector: AzureNetworkWatcherConnector, storage
):
    """Azure adds records to PT1H.json over the hour: each cycle forwards only the new records."""
    records = [tuple_record(0), tuple_record(1)]
    storage.write(BLOB, document(*records))
    assert flow_tuples(await collect(connector)) == ["0-0", "1-0"]

    records.append(tuple_record(2, tuples=2))
    storage.write(BLOB, document(*records))
    assert flow_tuples(await collect(connector)) == ["2-0", "2-1"]

    # Nothing new: nothing downloaded nor forwarded
    storage.downloads.clear()
    assert await collect(connector) == []
    assert storage.downloads == []

    assert flow_tuples(pushed_events(connector)) == ["0-0", "1-0", "2-0", "2-1"]
    assert connector.get_blob_states()[BLOB] == {
        "created": storage.blobs[BLOB].creation_time.isoformat(),
        "compressed": False,
        "offset": storage.blobs[BLOB].size,
        "records": 3,
        "checksum": record_checksum(records[-1]),
        "last_modified": storage.blobs[BLOB].last_modified.isoformat(),
    }


@pytest.mark.asyncio
async def test_network_watcher_late_record_in_another_blob_is_forwarded(
    connector: AzureNetworkWatcherConnector, storage
):
    """
    A record added to a blob with a time older than the last modification of another blob (the checkpoint) is
    forwarded (it was dropped by the previous versions).
    """
    t0 = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=5)
    storage.write("A/PT1H.json", document(tuple_record(0, t0)), modified_at=t0 + timedelta(seconds=59))
    storage.write("B/PT1H.json", document(tuple_record(1, t0)), modified_at=t0 + timedelta(seconds=30))
    assert sorted(flow_tuples(await collect(connector))) == ["0-0", "1-0"]

    storage.write(
        "B/PT1H.json",
        document(tuple_record(1, t0), tuple_record(2, t0 + timedelta(seconds=45))),
        modified_at=t0 + timedelta(seconds=90),
    )
    assert flow_tuples(await collect(connector)) == ["2-0"]


@pytest.mark.asyncio
async def test_network_watcher_migration_from_a_context_without_blob_states(
    connector: AzureNetworkWatcherConnector, storage
):
    """
    The previous versions saved no blob state: a blob that existed at the checkpoint forwards its records at or
    after the checkpoint, a blob created after the checkpoint forwards all its records.
    """
    checkpoint = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=10)
    with connector.context as cache:
        cache["last_event_date"] = checkpoint.isoformat()
        assert "blobs" not in cache

    storage.write(
        "old/PT1H.json",
        document(
            tuple_record(0, checkpoint - timedelta(minutes=5)), tuple_record(1, checkpoint + timedelta(seconds=30))
        ),
        created_at=checkpoint - timedelta(minutes=20),
        modified_at=checkpoint + timedelta(minutes=1),
    )
    storage.write(
        "new/PT1H.json",
        document(tuple_record(2, checkpoint - timedelta(minutes=5))),
        created_at=checkpoint + timedelta(seconds=1),
        modified_at=checkpoint + timedelta(minutes=1),
    )

    assert sorted(flow_tuples(await collect(connector))) == ["1-0", "2-0"]


@pytest.mark.asyncio
async def test_network_watcher_resume_after_failure_without_duplicates(
    connector: AzureNetworkWatcherConnector, storage
):
    """When a push fails in the middle of a blob, the next cycle resumes after the last forwarded batch."""
    connector.limit_of_events_to_push = 10
    storage.write(BLOB, document(*[tuple_record(index) for index in range(25)]))

    calls = 0

    async def push_then_fail(events: list[str]) -> list[str]:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise ConnectionError("intake unavailable")

        return events

    connector.push_data_to_intakes = AsyncMock(side_effect=push_then_fail)
    with pytest.raises(ConnectionError):
        await collect(connector)

    assert connector.get_blob_states()[BLOB]["records"] == 10

    connector.push_data_to_intakes = AsyncMock(side_effect=lambda events: events)
    assert flow_tuples(await collect(connector)) == [f"{index}-0" for index in range(10, 25)]


@pytest.mark.asyncio
async def test_network_watcher_invalid_record_is_skipped(connector: AzureNetworkWatcherConnector, storage):
    """A record not in the expected format is skipped with a warning, the other records are forwarded."""
    without_resource_id = tuple_record(1)
    del without_resource_id["resourceId"]
    invalid_time = {**tuple_record(3), "time": "not-a-time"}
    storage.write(BLOB, document(tuple_record(0), without_resource_id, tuple_record(2), invalid_time))

    assert flow_tuples(await collect(connector)) == ["0-0", "2-0"]
    warnings = logs(connector, "warning")
    assert len(warnings) == 1
    assert BLOB in warnings[0] and "2 records" in warnings[0] and "resourceId" in warnings[0]
