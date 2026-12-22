"""Tests related to connector."""

import gzip
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import meteorjson
import pytest
from sekoia_automation.module import Module

from connectors.blob import AzureBlobConnectorConfig, azure_blob
from connectors.blob.azure_flow_logs import AzureFlowLogsConnector
from connectors.blob.json_records import record_checksum
from tests.connector.blob import collect
from tests.connector.blob.test_azure_blob import FakeBlobStorage

BLOB = "flowLogResourceID=/SUBSCRIPTIONS/S/FLOWLOGS/F/y=2026/m=12/d=04/h=10/m=00/macAddress=M/PT1H.json"


@pytest.fixture
def connector(symphony_storage, container_name, account_name, account_key, session_faker, mock_push_data_to_intakes):
    module = Module()

    config = AzureBlobConnectorConfig(
        intake_key=session_faker.word(),
        container_name=container_name,
        account_name=account_name,
        account_key=account_key,
    )

    trigger = AzureFlowLogsConnector(
        module=module,
        data_path=symphony_storage,
    )

    # Mock the log function of trigger that requires network access to the api for reporting
    trigger.log = MagicMock()
    trigger.log_exception = MagicMock()

    trigger.push_data_to_intakes = mock_push_data_to_intakes

    trigger.configuration = config

    return trigger


@pytest.fixture
def storage(connector) -> FakeBlobStorage:
    fake_storage = FakeBlobStorage()
    connector._azure_blob_storage_wrapper = fake_storage

    with connector.context as cache:
        cache["last_event_date"] = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()

    return fake_storage


def flow_record(index: int, time: datetime | None = None, tuples: int = 1) -> dict[str, Any]:
    """A flow log record, whose flow tuples are named `<index>-<number>`."""
    return {
        "time": (time or datetime.now(timezone.utc)).isoformat(),
        "flowLogVersion": 4,
        "flowLogGUID": "flowLogGUID1",
        "macAddress": "112233445566",
        "category": "FlowLogFlowEvent",
        "operationName": "FlowLogFlowEvent",
        "flowRecords": {
            "flows": [
                {
                    "aclID": "aclID1",
                    "flowGroups": [{"rule": "Rule", "flowTuples": [f"{index}-{number}" for number in range(tuples)]}],
                }
            ]
        },
    }


def document(*records: Any) -> bytes:
    return meteorjson.dumps({"records": list(records)})


def flow_tuples(events: list[str]) -> list[str]:
    return [meteorjson.loads(event)["flow.0"] for event in events]


def pushed_events(connector) -> list[str]:
    return [event for call in connector.push_data_to_intakes.call_args_list for event in call.kwargs["events"]]


def blob_state(connector, name: str = BLOB) -> dict[str, Any] | None:
    return connector.get_blob_states().get(name)


def logs(connector, level: str) -> list[str]:
    return [call.kwargs["message"] for call in connector.log.call_args_list if call.kwargs.get("level") == level]


@pytest.mark.asyncio
async def test_flow_logs_last_event_date(connector):
    """
    Test `last_event_date`.

    Args:
        connector: AzureFlowLogsConnector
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


def test_flow_logs_format_record(connector):
    """A record gives one event per flow tuple, in the format of the previous versions."""
    data = meteorjson.dumps(
        {
            "records": [
                {
                    "time": "2022-09-14T09:00:52.5625085Z",
                    "flowLogVersion": 4,
                    "flowLogGUID": "guid",
                    "macAddress": "112233445566",
                    "operationName": "FlowLogFlowEvent",
                    "flowRecords": {
                        "flows": [
                            {"aclID": "acl1", "flowGroups": [{"rule": "r1", "flowTuples": ["t1", "t2"]}]},
                            {"aclID": "acl2", "flowGroups": [{"rule": "r2", "flowTuples": ["t3"]}]},
                        ]
                    },
                },
                {"time": "2022-09-14T09:00:52Z", "flowLogVersion": 4},
            ]
        }
    ).decode("utf-8")

    common = (
        '{"time":"2022-09-14T09:00:52.562508+00:00","flowLogVersion":4,"flowLogGUID":"guid",'
        '"macAddress":"112233445566","operationName":"FlowLogFlowEvent",'
    )
    assert connector.filter_blob_data(data) == [
        common + '"aclID":"acl1","rule":"r1","flow.0":"t1"}',
        common + '"aclID":"acl1","rule":"r1","flow.0":"t2"}',
        common + '"aclID":"acl2","rule":"r2","flow.0":"t3"}',
    ]
    # The record without flowLogGUID is skipped
    assert "1 records" in connector.log.call_args.kwargs["message"]
    assert connector.log.call_args.kwargs["level"] == "warning"


@pytest.mark.asyncio
async def test_flow_logs_empty_blob_is_not_downloaded(connector: AzureFlowLogsConnector, storage):
    """An empty blob has nothing to read."""
    storage.write(BLOB, b"")

    assert await collect(connector) == []
    assert storage.downloads == []


@pytest.mark.asyncio
async def test_flow_logs_get_network_watcher_data_1(connector: AzureFlowLogsConnector, storage, flow_logs_content):
    """A flow logs blob is forwarded."""
    storage.write(BLOB, flow_logs_content)

    result = await collect(connector)

    assert len(result) == 6
    assert result == connector.filter_blob_data(flow_logs_content.decode("utf-8"))


@pytest.mark.asyncio
async def test_flow_logs_get_network_watcher_data_2(
    connector: AzureFlowLogsConnector, storage, flow_logs_content, monkeypatch
):
    """A blob larger than a chunk is downloaded by several ranges."""
    monkeypatch.setattr(azure_blob, "READ_CHUNK_SIZE", 100)
    storage.write(BLOB, flow_logs_content)

    result = await collect(connector)

    assert result == connector.filter_blob_data(flow_logs_content.decode("utf-8"))
    assert len(storage.downloads) > 1
    assert all(length <= 100 for _, _, length in storage.downloads)


@pytest.mark.asyncio
async def test_flow_logs_get_network_watcher_data_3(connector: AzureFlowLogsConnector, storage, flow_logs_content):
    """A gzip blob is decompressed."""
    storage.write(BLOB + ".gz", gzip.compress(flow_logs_content))

    result = await collect(connector)

    assert result == connector.filter_blob_data(flow_logs_content.decode("utf-8"))


@pytest.mark.asyncio
async def test_flow_logs_records_added_over_cycles_are_forwarded_once(connector: AzureFlowLogsConnector, storage):
    """Azure adds records to PT1H.json over the hour: each cycle forwards only the new records."""
    records = [flow_record(0), flow_record(1)]
    storage.write(BLOB, document(*records))
    assert flow_tuples(await collect(connector)) == ["0-0", "1-0"]

    records.append(flow_record(2, tuples=2))
    storage.write(BLOB, document(*records))
    assert flow_tuples(await collect(connector)) == ["2-0", "2-1"]

    records.append(flow_record(3))
    storage.write(BLOB, document(*records))
    assert flow_tuples(await collect(connector)) == ["3-0"]

    # Nothing new: nothing downloaded nor forwarded
    storage.downloads.clear()
    assert await collect(connector) == []
    assert storage.downloads == []

    assert flow_tuples(pushed_events(connector)) == ["0-0", "1-0", "2-0", "2-1", "3-0"]
    assert blob_state(connector) == {
        "created": storage.blobs[BLOB].creation_time.isoformat(),
        "compressed": False,
        "offset": storage.blobs[BLOB].size,
        "records": 4,
        "checksum": record_checksum(records[-1]),
        "last_modified": storage.blobs[BLOB].last_modified.isoformat(),
    }


@pytest.mark.asyncio
async def test_flow_logs_late_record_in_another_blob_is_forwarded(connector: AzureFlowLogsConnector, storage):
    """
    A record added to a blob with a time older than the last modification of another blob (the checkpoint) is
    forwarded (it was dropped by the previous versions).
    """
    t0 = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=5)
    storage.write("A/PT1H.json", document(flow_record(0, t0)), modified_at=t0 + timedelta(seconds=59))
    storage.write("B/PT1H.json", document(flow_record(1, t0)), modified_at=t0 + timedelta(seconds=30))
    assert sorted(flow_tuples(await collect(connector))) == ["0-0", "1-0"]
    assert connector.last_event_date == t0 + timedelta(seconds=59)

    # B gets a record at t0+45s, older than the last modification of A
    storage.write(
        "B/PT1H.json",
        document(flow_record(1, t0), flow_record(2, t0 + timedelta(seconds=45))),
        modified_at=t0 + timedelta(seconds=90),
    )
    assert flow_tuples(await collect(connector)) == ["2-0"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "new_records,created_again",
    [
        ([flow_record(5)], True),
        ([flow_record(5), flow_record(6)], False),
        ([flow_record(5)], False),
    ],
    ids=["created again", "checksum mismatch", "fewer records"],
)
async def test_flow_logs_overwritten_blob_is_read_again(
    connector: AzureFlowLogsConnector, storage, new_records, created_again
):
    """A blob overwritten since it was read is read again from its start."""
    storage.write(BLOB, document(flow_record(0), flow_record(1)))
    assert flow_tuples(await collect(connector)) == ["0-0", "1-0"]

    storage.write(
        BLOB,
        document(*new_records),
        created_at=datetime.now(timezone.utc) + timedelta(seconds=1) if created_again else None,
    )
    assert flow_tuples(await collect(connector)) == [f"{index}-0" for index in range(5, 5 + len(new_records))]
    assert blob_state(connector)["records"] == len(new_records)
    if not created_again:
        assert any("overwritten" in message for message in logs(connector, "info"))


@pytest.mark.asyncio
async def test_flow_logs_incomplete_document_is_read_again(connector: AzureFlowLogsConnector, storage):
    """
    A document read while Azure commits a new record does not parse: nothing is forwarded, the state does not
    move, and the blob is read again at the next cycle.
    """
    records = [flow_record(0)]
    storage.write(BLOB, document(*records))
    assert flow_tuples(await collect(connector)) == ["0-0"]
    state = blob_state(connector)

    records += [flow_record(1), flow_record(2)]
    storage.write(BLOB, document(*records)[:-10])
    assert await collect(connector) == []
    assert blob_state(connector) == state
    assert any(BLOB in message for message in logs(connector, "warning"))

    storage.write(BLOB, document(*records))
    assert flow_tuples(await collect(connector)) == ["1-0", "2-0"]


@pytest.mark.asyncio
async def test_flow_logs_record_added_after_the_listing(connector: AzureFlowLogsConnector, storage):
    """
    Azure added a record to the blob after it was listed: the blob is read up to its listed size, whose last 2 bytes
    are now the start of the new record. The records the blob held when it was listed are forwarded without delay,
    the new record at the next cycle.
    """
    records = [flow_record(0)]
    storage.write(BLOB, document(*records))
    assert flow_tuples(await collect(connector)) == ["0-0"]

    records.append(flow_record(1))
    storage.write(BLOB, document(*records))
    # Committed after the listing
    storage.contents[BLOB] = document(*records, flow_record(2))

    assert flow_tuples(await collect(connector)) == ["1-0"]
    assert logs(connector, "warning") == []
    assert blob_state(connector)["records"] == 2

    records.append(flow_record(2))
    storage.write(BLOB, document(*records))
    assert flow_tuples(await collect(connector)) == ["2-0"]


@pytest.mark.asyncio
async def test_flow_logs_blob_missed_by_a_previous_listing_is_read_entirely(
    connector: AzureFlowLogsConnector, storage
):
    """
    A blob without reading state, modified after the records cutoff, was never read, even if the checkpoint moved
    past its creation or its last modification (e.g. modified on a page of the listing already read, while a later
    page held a more recent blob): all its records are forwarded.
    """
    now = datetime.now(timezone.utc).replace(microsecond=0)
    with connector.context as cache:
        cache["last_event_date"] = (now - timedelta(minutes=5)).isoformat()
        cache["records_cutoff"] = (now - timedelta(minutes=40)).isoformat()
        cache["blobs"] = {}

    storage.write(
        BLOB,
        document(flow_record(0, now - timedelta(minutes=32)), flow_record(1, now - timedelta(minutes=12))),
        created_at=now - timedelta(minutes=33),
        modified_at=now - timedelta(minutes=10),
    )
    # Read entirely by a previous version of the connector
    storage.write(
        "old/PT1H.json",
        document(flow_record(2, now - timedelta(minutes=50))),
        created_at=now - timedelta(minutes=55),
        modified_at=now - timedelta(minutes=45),
    )

    assert flow_tuples(await collect(connector)) == ["0-0", "1-0"]

    # Not downloaded again until modified
    storage.downloads.clear()
    assert await collect(connector) == []
    assert storage.downloads == []


@pytest.mark.asyncio
async def test_flow_logs_migration_cutoff_is_kept_after_the_first_cycle(connector: AzureFlowLogsConnector, storage):
    """
    A blob of the previous version of the connector first listed after the first cycle (e.g. not modified since
    the checkpoint, then appended) only forwards its records newer than the checkpoint of the previous version.
    """
    checkpoint = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=10)
    with connector.context as cache:
        cache["last_event_date"] = checkpoint.isoformat()

    old_records = [
        flow_record(0, checkpoint - timedelta(minutes=20)),
        flow_record(1, checkpoint - timedelta(minutes=8)),
    ]
    storage.write(
        "old/PT1H.json",
        document(*old_records),
        created_at=checkpoint - timedelta(minutes=25),
        modified_at=checkpoint - timedelta(minutes=5),
    )
    assert await collect(connector) == []

    storage.write("old/PT1H.json", document(*old_records, flow_record(2, checkpoint + timedelta(minutes=1))))
    assert flow_tuples(await collect(connector)) == ["2-0"]


@pytest.mark.asyncio
async def test_flow_logs_incomplete_new_blob_is_read_again(connector: AzureFlowLogsConnector, storage):
    """
    A new blob whose document does not parse is listed again until it is read, even once the checkpoint moved
    past its creation, and its records are all forwarded.
    """
    storage.write(BLOB, document(flow_record(0), flow_record(1))[:-1])
    assert await collect(connector) == []

    # Remembered, as not read yet
    assert blob_state(connector)["records"] == 0
    assert blob_state(connector)["offset"] == 0

    with connector.context as cache:
        cache["last_event_date"] = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()

    storage.write(BLOB, document(flow_record(0), flow_record(1)), modified_at=datetime.now(timezone.utc))
    assert flow_tuples(await collect(connector)) == ["0-0", "1-0"]


@pytest.mark.asyncio
async def test_flow_logs_invalid_blob_is_not_downloaded_again_until_modified(
    connector: AzureFlowLogsConnector, storage
):
    """A blob that is not a valid document and no longer modified is reported, and not downloaded at each cycle."""
    modified_at = datetime.now(timezone.utc) - timedelta(minutes=10)
    storage.write(BLOB, b'{"records":[{"time": "', modified_at=modified_at)

    assert await collect(connector) == []
    assert any(BLOB in message for message in logs(connector, "error"))

    storage.downloads.clear()
    assert await collect(connector) == []
    assert storage.downloads == []

    storage.write(BLOB, document(flow_record(0)))
    assert flow_tuples(await collect(connector)) == ["0-0"]


@pytest.mark.asyncio
async def test_flow_logs_migration_from_a_context_without_blob_states(connector: AzureFlowLogsConnector, storage):
    """
    The previous versions saved no blob state: a blob that existed at the checkpoint forwards its records at or
    after the checkpoint, a blob created after the checkpoint forwards all its records.
    """
    checkpoint = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=10)
    with connector.context as cache:
        cache["last_event_date"] = checkpoint.isoformat()
        assert "blobs" not in cache

    old_records = [
        flow_record(0, checkpoint - timedelta(minutes=15)),
        flow_record(1, checkpoint - timedelta(seconds=1)),
        flow_record(2, checkpoint),
        flow_record(3, checkpoint + timedelta(seconds=30)),
    ]
    storage.write(
        "old/PT1H.json",
        document(*old_records),
        created_at=checkpoint - timedelta(minutes=20),
        modified_at=checkpoint + timedelta(minutes=1),
    )
    storage.write(
        "new/PT1H.json",
        document(flow_record(4, checkpoint - timedelta(minutes=5)), flow_record(5, checkpoint + timedelta(minutes=1))),
        created_at=checkpoint + timedelta(seconds=1),
        modified_at=checkpoint + timedelta(minutes=1),
    )

    assert sorted(flow_tuples(await collect(connector))) == ["2-0", "3-0", "4-0", "5-0"]

    # Once read, a record added late to the old blob is forwarded
    storage.write("old/PT1H.json", document(*old_records, flow_record(6, checkpoint - timedelta(minutes=5))))
    assert flow_tuples(await collect(connector)) == ["6-0"]
    assert "skip_before" not in blob_state(connector, "old/PT1H.json")


@pytest.mark.asyncio
async def test_flow_logs_records_are_read_by_batches(connector: AzureFlowLogsConnector, storage):
    """Batches have at most `limit_of_events_to_push` events, and the events of a record are not split."""
    connector.limit_of_events_to_push = 10
    storage.write(BLOB, document(*[flow_record(index, tuples=3) for index in range(7)]))
    connector._blob_states = {}

    batches = [(events, state) async for events, state in connector.read_blob(storage.blobs[BLOB])]

    assert [len(events) for events, _ in batches] == [9, 9, 3]
    assert [state["records"] for _, state in batches] == [3, 6, 7]
    # The offset becomes the size of the blob with the last batch only
    assert [state["offset"] for _, state in batches] == [0, 0, storage.blobs[BLOB].size]


@pytest.mark.asyncio
async def test_flow_logs_resume_after_failure_without_duplicates(connector: AzureFlowLogsConnector, storage):
    """When a push fails in the middle of a blob, the next cycle resumes after the last forwarded batch."""
    connector.limit_of_events_to_push = 10
    records = [flow_record(index) for index in range(25)]
    storage.write(BLOB, document(*records))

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

    assert blob_state(connector)["records"] == 10
    assert blob_state(connector)["offset"] == 0

    # Listed again although the checkpoint moved past it
    with connector.context as cache:
        cache["last_event_date"] = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()

    connector.push_data_to_intakes = AsyncMock(side_effect=lambda events: events)
    result = await collect(connector)

    assert flow_tuples(result) == [f"{index}-0" for index in range(10, 25)]
    assert [len(call.kwargs["events"]) for call in connector.push_data_to_intakes.call_args_list] == [10, 5]


@pytest.mark.asyncio
async def test_flow_logs_invalid_record_is_skipped(connector: AzureFlowLogsConnector, storage):
    """A record not in the expected format is skipped with a warning, the other records are forwarded."""
    without_mac_address = flow_record(1)
    del without_mac_address["macAddress"]
    records = [flow_record(0), without_mac_address, flow_record(2), "not a record", {**flow_record(3), "time": "x"}]
    storage.write(BLOB, document(*records))

    assert flow_tuples(await collect(connector)) == ["0-0", "2-0"]
    warnings = logs(connector, "warning")
    assert len(warnings) == 1
    assert BLOB in warnings[0] and "3 records" in warnings[0] and "macAddress" in warnings[0]

    # The skipped records are not read again
    storage.write(BLOB, document(*records, flow_record(4)))
    assert flow_tuples(await collect(connector)) == ["4-0"]


@pytest.mark.asyncio
async def test_flow_logs_records_without_events_are_marked_as_read(connector: AzureFlowLogsConnector, storage):
    """A blob whose records give no events saves its state, and is not downloaded again."""
    record = flow_record(0)
    record["flowRecords"] = {"flows": []}
    storage.write(BLOB, document(record))

    assert await collect(connector) == []
    assert blob_state(connector)["records"] == 1

    storage.downloads.clear()
    assert await collect(connector) == []
    assert storage.downloads == []
