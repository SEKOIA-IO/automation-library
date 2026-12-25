from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, call, patch

import meteorjson
import pytest
from azure.core.exceptions import DeserializationError
from azure.mgmt.securityinsight.models import Incident, IncidentAdditionalData, IncidentLabel, IncidentOwnerInfo
from sekoia_automation import storage

from microsoft_sentinel import MicrosoftSentinelModule
from microsoft_sentinel.connector_microsoft_sentinel import MicrosoftSentineldConnector


def fake_push():
    """push_events_to_intakes returning one event id per event, like the intake."""
    return Mock(side_effect=lambda events: [f"id-{i}" for i in range(len(events))])


@pytest.fixture
def trigger(symphony_storage):
    module = MicrosoftSentinelModule()
    trigger = MicrosoftSentineldConnector(module=module, data_path=symphony_storage)
    trigger.module.configuration = {
        "tenant_id": "123456",
        "client_id": "my-id",
        "client_secret": "my-password",
        "subscription_id": "4feff6df-7454-4036-923d-7b2444462416",
        "resource_group": "resource_group",
        "workspace_name": "workspace_name",
    }

    trigger.configuration = {
        "frequency": 60,
        "chunk_size": 2,
        "intake_server": "https://intake.sekoia.io",
        "intake_key": "0123456789",
    }

    trigger.push_events_to_intakes = fake_push()
    trigger.log_exception = Mock()
    trigger.log = Mock()

    return trigger


@pytest.fixture
def additional_data_object():
    add_data = IncidentAdditionalData()
    add_data.additional_properties = {}
    add_data.alerts_count = 3
    add_data.bookmarks_count = 2
    add_data.comments_count = 1
    add_data.alert_product_names = ["alert_product_names"]
    add_data.tactics = ["tactics"]
    return add_data


@pytest.fixture
def incident_owner_object():
    owner_data = IncidentOwnerInfo()
    owner_data.additional_properties = {}
    owner_data.assigned_to = "Joe Done"
    owner_data.email = "joe.done@gmail.com"
    owner_data.user_principal_name = "Joe Done"
    owner_data.object_id = "123456"
    return owner_data


@pytest.fixture
def incident_labels_object():
    labels_data = IncidentLabel(label_name="label_name", label_type="label_type")
    labels_data.additional_properties = {}
    return labels_data


@pytest.fixture
def first_incident_item(incident_labels_object, incident_owner_object, additional_data_object):
    incident = Incident()
    incident.additional_properties = {}
    incident.id = "/subscriptions/f00000000-0000-0000-0000-000000000000/resourceGroups/resource_group/providers/Microsoft.SecurityInsights/Incidents/"
    incident.name = "7f744677-21e3-42c9"
    incident.type = "Microsoft.SecurityInsights/Incidents"
    incident.system_data = None
    incident.etag = "00000000-0000-0000-0000-000000000000"
    incident.additional_data = additional_data_object
    incident.classification = None
    incident.classification_comment = None
    incident.classification_reason = None
    incident.created_time_utc = datetime(2021, 9, 1, 0, 0, 0, 0, tzinfo=UTC)
    incident.description = "description"
    incident.first_activity_time_utc = datetime(2021, 9, 1, 0, 0, 1, 0, tzinfo=UTC)
    incident.incident_url = "https://incident_url"
    incident.incident_number = "incident_number"
    incident.labels = [incident_labels_object, incident_labels_object, incident_labels_object]
    incident.last_activity_time_utc = datetime(2021, 9, 1, 0, 0, 2, 0, tzinfo=UTC)
    incident.last_modified_time_utc = datetime(2021, 9, 1, 0, 0, 3, 0, tzinfo=UTC)
    incident.owner = incident_owner_object
    incident.related_alert_ids = ["related_alert_ids"]
    incident.severity = "severity"
    incident.status = "status"
    incident.title = "title"
    return incident


@pytest.fixture
def second_incident_item(incident_labels_object, incident_owner_object, additional_data_object):
    incident = Incident()
    incident.additional_properties = {}
    incident.id = "/subscriptions/f00000000-0000-0000-0000-000000000000/resourceGroups/resource_group/providers/Microsoft.SecurityInsights/Incidents/"
    incident.name = "8a855788-32f4-53da"
    incident.type = "Microsoft.SecurityInsights/Incidents"
    incident.system_data = None
    incident.etag = "00000000-0000-0000-0000-000000000000"
    incident.additional_data = additional_data_object
    incident.classification = None
    incident.classification_comment = None
    incident.classification_reason = None
    incident.created_time_utc = datetime(2021, 9, 1, 0, 0, 0, 0, tzinfo=UTC)
    incident.description = "description 2"
    incident.first_activity_time_utc = datetime(2021, 9, 1, 0, 0, 1, 0, tzinfo=UTC)
    incident.incident_url = "https://incident_url"
    incident.incident_number = "incident_number 2"
    incident.labels = [incident_labels_object, incident_labels_object, incident_labels_object]
    incident.last_activity_time_utc = datetime(2021, 9, 1, 0, 0, 2, 0, tzinfo=UTC)
    incident.last_modified_time_utc = datetime(2021, 9, 1, 0, 0, 3, 0, tzinfo=UTC)
    incident.owner = incident_owner_object
    incident.related_alert_ids = ["12E2837E", "12E2837E", "12E2837E"]
    incident.severity = "severity 2"
    incident.status = "status 2"
    incident.title = "title 2"
    return incident


@pytest.fixture
def incidents_list(first_incident_item, second_incident_item):
    return [first_incident_item, second_incident_item]


def test_to_RFC3339(trigger):
    assert trigger._to_RFC3339(datetime(2021, 9, 1, 0, 0, 0)) == "2021-09-01T00:00:00.000000Z"
    assert trigger._to_RFC3339(datetime(2021, 9, 1, 0, 0, 0, 1)) == "2021-09-01T00:00:00.000001Z"
    assert trigger._to_RFC3339(datetime(2021, 9, 2, 0, 0, 0, 1)) == "2021-09-02T00:00:00.000001Z"


def test_serialize_incident(trigger, first_incident_item):
    serialized_incident = trigger._serialize_incident(first_incident_item)
    assert isinstance(serialized_incident, dict)
    assert (
        serialized_incident["id"]
        == "/subscriptions/f00000000-0000-0000-0000-000000000000/resourceGroups/resource_group/providers/Microsoft.SecurityInsights/Incidents/"
    )
    assert serialized_incident["owner"]["assigned_to"] == "Joe Done"
    assert serialized_incident["additional_data"]["alerts_count"] == 3
    assert serialized_incident["labels"][0]["label_name"] == "label_name"
    assert serialized_incident["created_time_utc"] == "2021-09-01T00:00:00+00:00"
    assert serialized_incident["first_activity_time_utc"] == "2021-09-01T00:00:01+00:00"
    assert serialized_incident["last_activity_time_utc"] == "2021-09-01T00:00:02+00:00"


def test_get_incidents_without_batch(trigger, incidents_list):
    with (
        patch(
            "microsoft_sentinel.connector_microsoft_sentinel.MicrosoftSentineldConnector._incidents_iterator"
        ) as mock_incidents_iterator,
        patch(
            "microsoft_sentinel.connector_microsoft_sentinel.MicrosoftSentineldConnector._get_incident_entities"
        ) as mock_get_incident_entities,
    ):
        mock_incidents_iterator.return_value = incidents_list
        mock_get_incident_entities.return_value = [{"id": "dummy_entity_id"}]

        trigger.get_incidents()
        results = [c.kwargs["events"] for c in trigger.push_events_to_intakes.call_args_list]

        assert len(results[0]) == 2

        assert mock_get_incident_entities.call_count == len(incidents_list)
        assert mock_get_incident_entities.call_args_list == [call(incident.name) for incident in incidents_list]

        parsed_first = meteorjson.loads(results[0][0])
        assert parsed_first["title"] == "title"
        assert parsed_first["entities"] == [{"id": "dummy_entity_id"}]

        parsed_second = meteorjson.loads(results[0][1])
        assert parsed_second["title"] == "title 2"
        assert parsed_second["entities"] == [{"id": "dummy_entity_id"}]


def test_get_incident_entities_coverage(trigger):
    from unittest.mock import MagicMock

    from azure.core.exceptions import AzureError

    class EntityAsDict:
        def as_dict(self):
            return {"type": "as_dict"}

    mock_response = MagicMock()
    mock_response.entities = [EntityAsDict()]

    trigger.client = MagicMock()
    trigger.client.incidents.list_entities.return_value = mock_response

    res = trigger._get_incident_entities("inc1")
    assert len(res) == 1
    assert res[0] == {"type": "as_dict"}

    # Azure errors are handled
    trigger.client.incidents.list_entities.side_effect = AzureError("azure_err")
    assert trigger._get_incident_entities("inc1") == []

    # Test None / no entities
    mock_response_empty = MagicMock()
    mock_response_empty.entities = []

    # Test when response has no entities attribute at all
    mock_response_no_entities = MagicMock()
    del mock_response_no_entities.entities
    trigger.client.incidents.list_entities.side_effect = None
    trigger.client.incidents.list_entities.return_value = mock_response_no_entities
    assert trigger._get_incident_entities("inc1") == []
    trigger.client.incidents.list_entities.return_value = mock_response_empty
    assert trigger._get_incident_entities("inc1") == []


def test_run_method_coverage(trigger):
    from requests.exceptions import HTTPError

    # We will control the while loop by changing trigger._stop_event to True after one iteration
    def mock_get_incidents():
        trigger._stop_event.set()

    trigger.get_incidents = mock_get_incidents

    # normal run
    trigger._stop_event.clear()
    trigger.run()

    # HTTPError run
    def mock_get_incidents_http():
        trigger._stop_event.set()
        raise HTTPError("http error")

    trigger.get_incidents = mock_get_incidents_http
    trigger._stop_event.clear()
    trigger.run()

    # Exception run
    def mock_get_incidents_err():
        trigger._stop_event.set()
        raise Exception("generic error")

    trigger.get_incidents = mock_get_incidents_err
    trigger._stop_event.clear()

    import pytest

    with pytest.raises(Exception):
        trigger.run()


def test_get_incidents_persists_checkpoint(trigger, incidents_list, symphony_storage):
    most_recent = datetime.now(UTC) - timedelta(hours=1)
    incidents_list[0].created_time_utc = most_recent - timedelta(minutes=5)
    incidents_list[1].created_time_utc = most_recent

    with (
        patch(
            "microsoft_sentinel.connector_microsoft_sentinel.MicrosoftSentineldConnector._incidents_iterator"
        ) as mock_incidents_iterator,
        patch(
            "microsoft_sentinel.connector_microsoft_sentinel.MicrosoftSentineldConnector._get_incident_entities"
        ) as mock_get_incident_entities,
    ):
        mock_incidents_iterator.return_value = incidents_list
        mock_get_incident_entities.return_value = []

        trigger.get_incidents()

    assert trigger.push_events_to_intakes.called
    assert trigger.from_date == most_recent

    from microsoft_sentinel.metrics import EVENTS_LAG

    assert 3590 <= EVENTS_LAG.labels(intake_key="0123456789")._value.get() <= 3610

    # a new connector instance on the same data path resumes from the persisted checkpoint
    new_trigger = MicrosoftSentineldConnector(module=MicrosoftSentinelModule(), data_path=symphony_storage)
    assert new_trigger.cursor.offset == most_recent
    assert new_trigger.from_date == most_recent


def test_run_stops_promptly_while_waiting(trigger):
    import threading
    import time

    calls = []

    def mock_get_incidents():
        calls.append(1)

    trigger.get_incidents = mock_get_incidents
    trigger.configuration.frequency = 600

    thread = threading.Thread(target=trigger.run)
    start = time.monotonic()
    thread.start()
    time.sleep(0.2)
    trigger.stop()
    thread.join(timeout=5)

    assert not thread.is_alive()
    assert time.monotonic() - start < 5
    assert calls == [1]


@pytest.mark.parametrize(("chunk_size", "expected"), [(2, 2), (1000, 1000), (5000, 1000), (0, 1), (-3, 1)])
def test_batch_limit(trigger, chunk_size, expected):
    trigger.configuration.chunk_size = chunk_size
    assert trigger.batch_limit == expected


def test_get_incidents_batches_by_chunk_size(trigger, incidents_list, first_incident_item):
    import copy

    third = copy.deepcopy(first_incident_item)
    third.name = "third"
    incidents = [*incidents_list, third]

    with (
        patch(
            "microsoft_sentinel.connector_microsoft_sentinel.MicrosoftSentineldConnector._incidents_iterator"
        ) as mock_incidents_iterator,
        patch(
            "microsoft_sentinel.connector_microsoft_sentinel.MicrosoftSentineldConnector._get_incident_entities"
        ) as mock_get_incident_entities,
    ):
        mock_incidents_iterator.return_value = incidents
        mock_get_incident_entities.return_value = []

        trigger.get_incidents()

    # chunk_size is 2 in the fixture
    assert [len(c.kwargs["events"]) for c in trigger.push_events_to_intakes.call_args_list] == [2, 1]


def test_to_RFC3339_converts_to_utc(trigger):
    from datetime import timezone

    paris_summer = timezone(timedelta(hours=2))
    assert trigger._to_RFC3339(datetime(2021, 9, 1, 2, 0, 0, tzinfo=paris_summer)) == "2021-09-01T00:00:00.000000Z"
    assert trigger._to_RFC3339(datetime(2021, 9, 1, 0, 0, 0, tzinfo=UTC)) == "2021-09-01T00:00:00.000000Z"
    # naive datetimes are considered as UTC
    assert trigger._to_RFC3339(datetime(2021, 9, 1, 0, 0, 0)) == "2021-09-01T00:00:00.000000Z"
    assert trigger._to_RFC3339(None) is None


def test_get_incidents_empty(trigger):
    from microsoft_sentinel.metrics import EVENTS_LAG

    EVENTS_LAG.labels(intake_key="0123456789").set(42)
    initial_offset = trigger.cursor.offset

    with patch(
        "microsoft_sentinel.connector_microsoft_sentinel.MicrosoftSentineldConnector._incidents_iterator"
    ) as mock_incidents_iterator:
        mock_incidents_iterator.return_value = iter([])
        trigger.get_incidents()

    trigger.push_events_to_intakes.assert_not_called()
    assert trigger.cursor.offset == initial_offset
    # no checkpoint yet: the cursor starts 1 day ago, the lag is measured from it
    assert 86390 <= EVENTS_LAG.labels(intake_key="0123456789")._value.get() <= 86410


def test_events_lag_when_nothing_new(trigger, first_incident_item):
    from microsoft_sentinel.metrics import EVENTS_LAG

    t0 = datetime.now(UTC) - timedelta(minutes=10)
    a = make_incident(first_incident_item, "A", t0)
    poll(trigger, [a])
    assert 590 <= EVENTS_LAG.labels(intake_key="0123456789")._value.get() <= 610

    # A is returned again by the lookback window, nothing new: the lag is still measured from the checkpoint
    EVENTS_LAG.labels(intake_key="0123456789").set(0)
    assert poll(trigger, [a]) == []
    assert 590 <= EVENTS_LAG.labels(intake_key="0123456789")._value.get() <= 610


def test_get_incidents_consumes_iterator_once(trigger, incidents_list):
    # the incidents iterator is a one-shot pager: every item must be forwarded, including the first one
    with (
        patch(
            "microsoft_sentinel.connector_microsoft_sentinel.MicrosoftSentineldConnector._incidents_iterator"
        ) as mock_incidents_iterator,
        patch(
            "microsoft_sentinel.connector_microsoft_sentinel.MicrosoftSentineldConnector._get_incident_entities"
        ) as mock_get_incident_entities,
    ):
        mock_incidents_iterator.return_value = iter(incidents_list)
        mock_get_incident_entities.return_value = []
        trigger.get_incidents()

    assert mock_incidents_iterator.call_count == 1
    assert sum(len(c.kwargs["events"]) for c in trigger.push_events_to_intakes.call_args_list) == 2


def test_entities_azure_error_forwards_incident_and_counts(trigger, first_incident_item):
    from unittest.mock import MagicMock

    from azure.core.exceptions import AzureError

    from microsoft_sentinel.metrics import ENTITIES_FETCH_ERRORS

    counter = ENTITIES_FETCH_ERRORS.labels(intake_key="0123456789")
    errors_before = counter._value.get()

    trigger.client = MagicMock()
    trigger.client.incidents.list_entities.side_effect = AzureError("boom")

    with patch(
        "microsoft_sentinel.connector_microsoft_sentinel.MicrosoftSentineldConnector._incidents_iterator"
    ) as mock_incidents_iterator:
        mock_incidents_iterator.return_value = [first_incident_item]
        trigger.get_incidents()

    events = [e for c in trigger.push_events_to_intakes.call_args_list for e in c.kwargs["events"]]
    assert len(events) == 1
    assert meteorjson.loads(events[0])["entities"] == []
    assert counter._value.get() == errors_before + 1
    warnings = [c for c in trigger.log.call_args_list if c.kwargs.get("level") == "warning"]
    assert any(first_incident_item.name in c.kwargs["message"] for c in warnings)


def test_entities_null_entries_are_skipped(trigger):
    from unittest.mock import MagicMock

    entity = MagicMock()
    entity.as_dict.return_value = {"kind": "Ip"}
    trigger.client = MagicMock()
    trigger.client.incidents.list_entities.return_value.entities = [None, entity]

    assert trigger._get_incident_entities("incident-1") == [{"kind": "Ip"}]


@pytest.mark.parametrize(
    "error",
    [DeserializationError("malformed entity"), KeyError("kind"), TypeError("bad type"), ValueError("bad value")],
)
def test_entities_malformed_data_is_charged_to_the_incident(trigger, first_incident_item, error):
    from unittest.mock import MagicMock

    from microsoft_sentinel.metrics import ENTITIES_FETCH_ERRORS

    counter = ENTITIES_FETCH_ERRORS.labels(intake_key="0123456789")
    errors_before = counter._value.get()
    trigger.client = MagicMock()
    trigger.client.incidents.list_entities.side_effect = error

    with patch(
        "microsoft_sentinel.connector_microsoft_sentinel.MicrosoftSentineldConnector._incidents_iterator"
    ) as mock_incidents_iterator:
        mock_incidents_iterator.return_value = [first_incident_item]
        trigger.get_incidents()

    events = [meteorjson.loads(e) for c in trigger.push_events_to_intakes.call_args_list for e in c.kwargs["events"]]
    assert [(e["name"], e["entities"]) for e in events] == [(first_incident_item.name, [])]
    assert counter._value.get() == errors_before + 1


def test_unexpected_error_propagates(trigger, first_incident_item):
    with (
        patch(
            "microsoft_sentinel.connector_microsoft_sentinel.MicrosoftSentineldConnector._incidents_iterator"
        ) as mock_incidents_iterator,
        patch(
            "microsoft_sentinel.connector_microsoft_sentinel.MicrosoftSentineldConnector._get_incident_entities",
            return_value=[],
        ),
        patch(
            "microsoft_sentinel.connector_microsoft_sentinel.MicrosoftSentineldConnector._serialize_incident",
            side_effect=RuntimeError("bug"),
        ),
    ):
        mock_incidents_iterator.return_value = [first_incident_item]
        with pytest.raises(RuntimeError, match="bug"):
            trigger.get_incidents()

    trigger.push_events_to_intakes.assert_not_called()


def test_serialize_incident_with_azure_models(trigger, first_incident_item):
    from azure.mgmt.securityinsight.models import SystemData

    first_incident_item.system_data = SystemData(
        created_by="someone", created_at=datetime(2021, 9, 1, tzinfo=UTC), last_modified_by_type="User"
    )

    serialized = trigger._serialize_incident(first_incident_item)
    assert serialized["system_data"]["created_by"] == "someone"
    event = meteorjson.loads(meteorjson.dumps(serialized))
    assert event["system_data"]["created_at"].startswith("2021-09-01T00:00:00")
    assert event["system_data"]["last_modified_by_type"] == "User"


def test_run_retries_deserialization_errors(trigger):
    polls, waits = run_with_polls(trigger, [DeserializationError("cannot deserialize incident"), None])

    assert len(polls) == 2
    assert waits == [60, 60]
    trigger.log_exception.assert_called_once()


def make_incident(base, name, created, status="New", last_modified=None):
    import copy

    incident = copy.deepcopy(base)
    incident.name = name
    incident.created_time_utc = created
    incident.last_modified_time_utc = last_modified or created
    incident.status = status
    return incident


def poll(connector, incidents):
    connector.push_events_to_intakes.reset_mock()
    with (
        patch(
            "microsoft_sentinel.connector_microsoft_sentinel.MicrosoftSentineldConnector._incidents_iterator"
        ) as mock_incidents_iterator,
        patch(
            "microsoft_sentinel.connector_microsoft_sentinel.MicrosoftSentineldConnector._get_incident_entities"
        ) as mock_get_incident_entities,
    ):
        mock_incidents_iterator.return_value = iter(incidents)
        mock_get_incident_entities.return_value = []
        connector.get_incidents()
    return [
        (event["name"], event["status"])
        for c in connector.push_events_to_intakes.call_args_list
        for event in map(meteorjson.loads, c.kwargs["events"])
    ]


def test_incidents_iterator_filters_and_orders_on_created_time(trigger):
    from unittest.mock import MagicMock

    trigger.client = MagicMock()
    trigger.from_date = datetime(2021, 9, 1, 2, 0, 0, tzinfo=timezone_plus_2())

    trigger._incidents_iterator()

    trigger.client.incidents.list.assert_called_once_with(
        resource_group_name="resource_group",
        workspace_name="workspace_name",
        # 5 minutes lookback before the checkpoint, in UTC
        filter="properties/createdTimeUtc ge 2021-08-31T23:55:00.000000Z",
        orderby="properties/createdTimeUtc asc",
    )


def timezone_plus_2():
    from datetime import timezone

    return timezone(timedelta(hours=2))


def test_boundary_incidents_are_deduplicated(trigger, first_incident_item):
    t1 = datetime.now(UTC) - timedelta(minutes=10)
    t2 = t1 + timedelta(minutes=1)
    a = make_incident(first_incident_item, "A", t1)
    b = make_incident(first_incident_item, "B", t2)
    c = make_incident(first_incident_item, "C", t2)

    assert poll(trigger, [a, b]) == [("A", "New"), ("B", "New")]
    assert trigger.cursor.offset == t2

    # `ge` on the checkpoint returns B again, and C shares the boundary timestamp but was not visible before
    assert poll(trigger, [b, c]) == [("C", "New")]
    assert trigger.cursor.offset == t2

    # nothing new: no push, no lag
    assert poll(trigger, [b, c]) == []
    trigger.push_events_to_intakes.assert_not_called()


def test_duplicate_in_same_poll_is_forwarded_once(trigger, first_incident_item):
    t1 = datetime.now(UTC) - timedelta(minutes=10)
    a = make_incident(first_incident_item, "A", t1)
    assert poll(trigger, [a, a]) == [("A", "New")]


def test_modified_incident_is_not_forwarded_again(trigger, first_incident_item, symphony_storage):
    t1 = datetime.now(UTC) - timedelta(minutes=10)
    a = make_incident(first_incident_item, "A", t1)
    # same incident, same creation date, modified later (status change)
    a_modified = make_incident(first_incident_item, "A", t1, status="Active", last_modified=t1 + timedelta(minutes=3))

    assert poll(trigger, [a]) == [("A", "New")]
    assert poll(trigger, [a_modified]) == []
    assert trigger.cursor.offset == t1

    # neither after a restart
    restarted = new_connector(trigger.module, trigger.configuration, symphony_storage)
    assert poll(restarted, [a_modified]) == []


def test_boundary_dedup_survives_restart(trigger, first_incident_item, symphony_storage):
    t1 = datetime.now(UTC) - timedelta(minutes=10)
    a = make_incident(first_incident_item, "A", t1)
    b = make_incident(first_incident_item, "B", t1)
    c = make_incident(first_incident_item, "C", t1)
    assert poll(trigger, [a, b]) == [("A", "New"), ("B", "New")]

    restarted = MicrosoftSentineldConnector(module=trigger.module, data_path=symphony_storage)
    restarted.configuration = trigger.configuration
    restarted.push_events_to_intakes = fake_push()
    restarted.log = Mock()
    restarted.log_exception = Mock()

    assert restarted.from_date == t1
    assert poll(restarted, [a, b, c]) == [("C", "New")]


@pytest.mark.parametrize("failed_push_ids", [[], ["id-0"]], ids=["no-event-id", "partial-event-ids"])
def test_checkpoint_advanced_per_batch(trigger, first_incident_item, symphony_storage, failed_push_ids):
    from microsoft_sentinel.errors import IncidentsForwardError

    t0 = datetime.now(UTC) - timedelta(minutes=10)
    incidents = [make_incident(first_incident_item, name, t0 + timedelta(seconds=i)) for i, name in enumerate("ABCDE")]

    offsets_at_push = []

    def push(events):
        offsets_at_push.append(trigger.cursor.offset)
        if len(offsets_at_push) == 2:
            # the SDK logs and swallows the intake errors: it returns fewer event ids than events
            return failed_push_ids
        return [f"id-{i}" for i in range(len(events))]

    trigger.push_events_to_intakes = Mock(side_effect=push)

    # chunk_size is 2: batch [A, B] is pushed, batch [C, D] is not (fully) accepted
    with pytest.raises(IncidentsForwardError):
        poll(trigger, incidents)

    # the checkpoint was persisted after the first batch, and not advanced by the failed one
    assert offsets_at_push[1] == t0 + timedelta(seconds=1)
    assert trigger.cursor.offset == t0 + timedelta(seconds=1)
    # C and D are not marked as forwarded
    assert sorted(persisted_dedup_keys(symphony_storage)) == [
        "A",
        "B",
    ]

    # the next poll does not re-send A nor B, and collects C and D again
    assert poll(trigger, incidents) == [("C", "New"), ("D", "New"), ("E", "New")]

    # a restarted connector resumes after E
    restarted = new_connector(trigger.module, trigger.configuration, symphony_storage)
    assert restarted.from_date == t0 + timedelta(seconds=4)
    assert poll(restarted, incidents) == []


def test_oversize_incident_is_dropped_and_not_blocking(trigger, first_incident_item):
    t0 = datetime.now(UTC) - timedelta(minutes=10)
    a = make_incident(first_incident_item, "A", t0)
    huge = make_incident(first_incident_item, "HUGE", t0 + timedelta(seconds=1))
    huge.description = "x" * 300_000
    trigger.put_discarded_events = Mock()

    # the SDK would silently discard HUGE: it is dropped before pushing so the event ids count is exact
    assert poll(trigger, [a, huge]) == [("A", "New")]
    assert trigger.cursor.offset == t0 + timedelta(seconds=1)
    warnings = [c.kwargs["message"] for c in trigger.log.call_args_list if c.kwargs.get("level") == "warning"]
    assert any("HUGE" in message for message in warnings)
    # and counted in the discarded events metric of the SDK
    trigger.put_discarded_events.assert_called_once_with(intake_key="0123456789", count=1)


def test_run_retries_forward_errors(trigger):
    from microsoft_sentinel.errors import IncidentsForwardError

    polls, waits = run_with_polls(trigger, [IncidentsForwardError("intake down"), None])
    assert len(polls) == 2
    assert waits == [60, 60]


def run_with_polls(connector, outcomes):
    """Run the connector loop over the given get_incidents outcomes (None = success) and return the waits."""
    outcomes = list(outcomes)
    polls = []
    waits = []

    def get_incidents():
        outcome = outcomes[len(polls)]
        polls.append(outcome)
        if isinstance(outcome, BaseException):
            raise outcome

    def wait(timeout):
        waits.append(timeout)
        if len(waits) == len(outcomes):
            connector._stop_event.set()
        return connector._stop_event.is_set()

    connector.get_incidents = get_incidents
    connector._stop_event.wait = wait
    connector.run()
    return polls, waits


def test_run_keeps_polling_after_azure_error(trigger):
    from azure.core.exceptions import AzureError, HttpResponseError

    polls, waits = run_with_polls(trigger, [HttpResponseError("list failed"), AzureError("paging failed"), None])

    assert len(polls) == 3
    # backoff on consecutive failures, then the normal polling interval after the successful poll
    assert waits == [60, 120, 60]
    assert trigger.log_exception.call_count == 2


def test_run_updates_events_lag_on_failed_polls(trigger):
    from azure.core.exceptions import AzureError

    from microsoft_sentinel.metrics import EVENTS_LAG

    gauge = EVENTS_LAG.labels(intake_key="0123456789")
    gauge.set(0)
    trigger.cursor.offset = datetime.now(UTC) - timedelta(minutes=10)

    run_with_polls(trigger, [AzureError("unavailable")])

    assert 590 <= gauge._value.get() <= 610


def test_run_backoff_is_capped_and_reset_after_success(trigger):
    from azure.core.exceptions import AzureError

    error = AzureError("unavailable")
    _, waits = run_with_polls(trigger, [error] * 5 + [None, error])

    assert waits == [60, 120, 240, 300, 300, 60, 60]


def test_run_raises_unexpected_errors(trigger):
    with pytest.raises(ValueError):
        run_with_polls(trigger, [ValueError("bug")])


def new_connector(module, configuration, data_path):
    # a restarted connector runs in a new process: drop the files the SDK keeps in memory (e.g. the checkpoint),
    # so the connector reads them again from the disk
    storage._SHARED_STATES.clear()
    connector = MicrosoftSentineldConnector(module=module, data_path=data_path)
    connector.configuration = configuration
    connector.push_events_to_intakes = fake_push()
    connector.log = Mock()
    connector.log_exception = Mock()
    return connector


def persisted_dedup_keys(data_path):
    return meteorjson.loads((data_path / "incidents_dedup.json").read_bytes())["keys"]


def test_late_incident_within_lookback_is_forwarded(trigger, first_incident_item, symphony_storage):
    t0 = datetime.now(UTC) - timedelta(minutes=30)
    a = make_incident(first_incident_item, "A", t0)
    b = make_incident(first_incident_item, "B", t0 + timedelta(minutes=2))
    late = make_incident(first_incident_item, "LATE", t0 + timedelta(minutes=1))
    c = make_incident(first_incident_item, "C", t0 + timedelta(minutes=3))

    assert poll(trigger, [a, b]) == [("A", "New"), ("B", "New")]
    assert trigger.cursor.offset == t0 + timedelta(minutes=2)

    from microsoft_sentinel.metrics import INCOMING_EVENTS

    collected = INCOMING_EVENTS.labels(intake_key="0123456789")
    collected_before = collected._value.get()

    # LATE became visible after the first poll with a creation date older than the checkpoint
    assert poll(trigger, [a, late, b]) == [("LATE", "New")]
    # only the newly forwarded incident is counted as collected
    assert collected._value.get() == collected_before + 1
    # the checkpoint never moves backward
    assert trigger.cursor.offset == t0 + timedelta(minutes=2)

    # the incidents of the window are not sent again after a restart
    restarted = new_connector(trigger.module, trigger.configuration, symphony_storage)
    assert poll(restarted, [a, late, b, c]) == [("C", "New")]
    assert restarted.cursor.offset == t0 + timedelta(minutes=3)


def test_dedup_keys_older_than_lookback_are_pruned(trigger, first_incident_item, symphony_storage):
    t0 = datetime.now(UTC) - timedelta(minutes=30)
    a = make_incident(first_incident_item, "A", t0)
    b = make_incident(first_incident_item, "B", t0 + timedelta(minutes=4))
    c = make_incident(first_incident_item, "C", t0 + timedelta(minutes=10))

    poll(trigger, [a, b])
    assert set(persisted_dedup_keys(symphony_storage)) == {
        "A",
        "B",
    }

    # the keys are saved before the checkpoint moves to t0 + 10 min, so they are pruned against the window of
    # the previous checkpoint (t0 + 4 min): a restart from it still knows A and B
    poll(trigger, [c])
    assert set(persisted_dedup_keys(symphony_storage)) == {"A", "B", "C"}

    # on the next batch, A and B are out of the [checkpoint - 5 min, checkpoint] window of t0 + 10 min
    d = make_incident(first_incident_item, "D", t0 + timedelta(minutes=11))
    poll(trigger, [d])
    assert persisted_dedup_keys(symphony_storage) == {
        "C": (t0 + timedelta(minutes=10)).isoformat(),
        "D": (t0 + timedelta(minutes=11)).isoformat(),
    }
    assert list(trigger._forwarded) == ["C", "D"]

    restarted = new_connector(trigger.module, trigger.configuration, symphony_storage)
    assert list(restarted._forwarded) == ["C", "D"]


def test_dedup_keys_hard_cap(trigger, first_incident_item, symphony_storage):
    t0 = datetime.now(UTC) - timedelta(minutes=30)
    incidents = [make_incident(first_incident_item, name, t0 + timedelta(seconds=i)) for i, name in enumerate("ABC")]

    with patch("microsoft_sentinel.connector_microsoft_sentinel.DEDUP_CACHE_SIZE", 2):
        connector = new_connector(trigger.module, trigger.configuration, symphony_storage)
    connector.configuration.chunk_size = 10

    assert len(poll(connector, incidents)) == 3
    # only the 2 most recent incidents are remembered and persisted
    assert sorted(persisted_dedup_keys(symphony_storage)) == [
        "B",
        "C",
    ]


def test_dedup_keys_are_saved_before_the_checkpoint(trigger, first_incident_item, symphony_storage):
    from sekoia_automation.checkpoint import CheckpointDatetime, CheckpointDatetimeBase

    t0 = datetime.now(UTC) - timedelta(minutes=10)
    a = make_incident(first_incident_item, "A", t0)
    b = make_incident(first_incident_item, "B", t0 + timedelta(seconds=1))
    c = make_incident(first_incident_item, "C", t0 + timedelta(seconds=2))
    assert poll(trigger, [a]) == [("A", "New")]

    def stop(self, value):
        raise RuntimeError("connector stopped")

    # the connector stops after pushing [B, C], before the checkpoint moves past them
    with (
        patch.object(CheckpointDatetime, "offset", property(CheckpointDatetimeBase.offset.fget, stop)),
        pytest.raises(RuntimeError),
    ):
        poll(trigger, [a, b, c])

    # it restarts from the previous checkpoint and does not forward B and C again
    restarted = new_connector(trigger.module, trigger.configuration, symphony_storage)
    assert restarted.from_date == t0
    assert poll(restarted, [a, b, c]) == []


@pytest.mark.parametrize(
    "content",
    [
        b'{"keys": {"A": "not a date"}}',
        b'{"keys": {"A": 12}}',
        b'{"keys": ["A"]}',
        b"[1, 2]",
        b'{"keys": {"A": "2026-',
    ],
    ids=["invalid-date", "not-a-string", "keys-not-a-dict", "not-an-object", "truncated"],
)
def test_invalid_dedup_file_is_ignored(trigger, first_incident_item, symphony_storage, content):
    (symphony_storage / "incidents_dedup.json").write_bytes(content)

    with patch.object(MicrosoftSentineldConnector, "log") as log:
        connector = new_connector(trigger.module, trigger.configuration, symphony_storage)

    # the connector starts with an empty deduplication instead of crashing on every restart
    assert len(connector._forwarded) == 0
    log.assert_called_once()
    assert log.call_args.kwargs["level"] == "warning"

    a = make_incident(first_incident_item, "A", datetime.now(UTC) - timedelta(minutes=10))
    assert poll(connector, [a]) == [("A", "New")]
    assert list(persisted_dedup_keys(symphony_storage)) == ["A"]


def test_naive_dates_in_dedup_file_are_utc(trigger, first_incident_item, symphony_storage):
    t0 = (datetime.now(UTC) - timedelta(minutes=10)).replace(microsecond=0)
    (symphony_storage / "incidents_dedup.json").write_bytes(
        meteorjson.dumps({"keys": {"A": t0.replace(tzinfo=None).isoformat()}})
    )

    connector = new_connector(trigger.module, trigger.configuration, symphony_storage)
    assert connector._forwarded["A"] == t0

    # the naive date can be compared with the checkpoint when the keys are pruned
    b = make_incident(first_incident_item, "B", t0 + timedelta(seconds=1))
    assert poll(connector, [make_incident(first_incident_item, "A", t0), b]) == [("B", "New")]


def accepting_push(acceptances):
    """push_events_to_intakes accepting (True) or rejecting (False) the successive batches."""
    outcomes = iter(acceptances)
    return Mock(side_effect=lambda events: [f"id-{i}" for i in range(len(events))] if next(outcomes) else [])


def test_collected_events_are_counted_once_per_batch(trigger, first_incident_item):
    from microsoft_sentinel.errors import IncidentsForwardError
    from microsoft_sentinel.metrics import INCOMING_EVENTS

    t0 = datetime.now(UTC) - timedelta(minutes=10)
    incidents = [make_incident(first_incident_item, name, t0 + timedelta(seconds=i)) for i, name in enumerate("AB")]
    trigger.push_events_to_intakes = accepting_push([False, True])
    collected = INCOMING_EVENTS.labels(intake_key="0123456789")
    collected_before = collected._value.get()

    with pytest.raises(IncidentsForwardError):
        poll(trigger, incidents)
    assert collected._value.get() == collected_before

    poll(trigger, incidents)
    assert collected._value.get() == collected_before + 2


@pytest.mark.parametrize("failed_push_ids", [[], ["id-0"]], ids=["no-event-id", "partial-event-ids"])
def test_batch_rejected_repeatedly_is_given_up(trigger, first_incident_item, symphony_storage, failed_push_ids):
    from microsoft_sentinel.connector_microsoft_sentinel import MAX_FORWARD_ATTEMPTS
    from microsoft_sentinel.errors import IncidentsForwardError

    t0 = datetime.now(UTC) - timedelta(minutes=10)
    a = make_incident(first_incident_item, "A", t0)
    b = make_incident(first_incident_item, "B", t0 + timedelta(seconds=1))
    c = make_incident(first_incident_item, "C", t0 + timedelta(seconds=2))
    # the intake rejects the batch [A, B] on every attempt (e.g. a 4xx on a malformed payload)
    trigger.push_events_to_intakes = Mock(return_value=failed_push_ids)
    trigger.put_discarded_events = Mock()
    checkpoint = trigger.cursor.offset

    for _ in range(MAX_FORWARD_ATTEMPTS - 1):
        with pytest.raises(IncidentsForwardError):
            poll(trigger, [a, b])
        assert trigger.cursor.offset == checkpoint

    # the last attempt gives up on the batch instead of blocking the collection forever
    assert poll(trigger, [a, b]) == [("A", "New"), ("B", "New")]
    assert trigger.cursor.offset == t0 + timedelta(seconds=1)
    assert sorted(persisted_dedup_keys(symphony_storage)) == ["A", "B"]
    errors = [c.kwargs["message"] for c in trigger.log.call_args_list if c.kwargs.get("level") == "error"]
    assert errors == [
        f"Giving up on {2 - len(failed_push_ids)} of 2 incidents not accepted by the intake after "
        f"{MAX_FORWARD_ATTEMPTS} attempts: the checkpoint moves past their batch"
    ]
    trigger.put_discarded_events.assert_called_once_with(intake_key="0123456789", count=2 - len(failed_push_ids))

    # the collection goes on with the next incidents
    trigger.push_events_to_intakes = fake_push()
    assert poll(trigger, [a, b, c]) == [("C", "New")]


def test_forward_attempts_restart_after_an_accepted_batch(trigger, first_incident_item):
    from microsoft_sentinel.errors import IncidentsForwardError

    t0 = datetime.now(UTC) - timedelta(minutes=10)
    incidents = [make_incident(first_incident_item, name, t0 + timedelta(seconds=i)) for i, name in enumerate("ABCD")]
    trigger.push_events_to_intakes = accepting_push([False, False, True, False, False])

    for _ in range(2):
        with pytest.raises(IncidentsForwardError):
            poll(trigger, incidents[:2])
    assert poll(trigger, incidents[:2]) == [("A", "New"), ("B", "New")]

    # the batch [C, D] has its own attempts: its second failure is not given up
    for _ in range(2):
        with pytest.raises(IncidentsForwardError):
            poll(trigger, incidents)
    assert trigger.cursor.offset == t0 + timedelta(seconds=1)
