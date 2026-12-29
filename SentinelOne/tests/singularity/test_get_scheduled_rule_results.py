import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
from gql.transport.exceptions import TransportQueryError, TransportServerError

from sentinelone_module.singularity.get_scheduled_rule_results import GetScheduledRuleResultsAction

NUMBER = "4444444444444444444"
ALERT_ID = "00000000-0000-4000-8000-000000000004"
FOUND = {"alerts": {"edges": [{"node": {"id": ALERT_ID}}]}}


def answer(*tables):
    results = [
        {"is_truncated": is_truncated, "table": {"columns": columns, "rows": rows}, "type": "ScheduledRuleResult"}
        for columns, rows, is_truncated in tables
    ]
    return {"alertWithRawIndicators": {"rawIndicators": [{"raw_data": json.dumps(result)} for result in results]}}


TABLE = answer((["src_ip", "logins"], [["192.0.2.1", 3], ["192.0.2.2", 1]], False))


@pytest.fixture
def transport():
    with patch("sentinelone_module.singularity.client.AIOHTTPTransport") as transport:
        yield transport


@pytest.fixture
def execute(transport):
    # Patched below SingularityClient.query, so that gql parses the queries
    with patch("sentinelone_module.singularity.client.Client") as client:
        client.return_value.close_async = AsyncMock()
        client.return_value.execute_async = AsyncMock()
        yield client.return_value.execute_async


@pytest.fixture
def action(sentinelone_module, symphony_storage):
    return GetScheduledRuleResultsAction(module=sentinelone_module, data_path=symphony_storage)


def sent(execute):
    return [call.kwargs["variable_values"] for call in execute.await_args_list]


@pytest.mark.parametrize("alert_id", [NUMBER, f" {NUMBER}\n"])
def test_number_of_the_alert(action, execute, alert_id):
    execute.side_effect = [FOUND, TABLE]

    assert action.run({"alert_id": alert_id}) == {
        "rows": [{"src_ip": "192.0.2.1", "logins": 3}, {"src_ip": "192.0.2.2", "logins": 1}],
        "is_truncated": False,
    }
    assert sent(execute) == [{"externalId": NUMBER}, {"id": ALERT_ID}]


def test_request_to_the_console(action, execute, transport):
    execute.side_effect = [FOUND, TABLE]

    action.run({"alert_id": NUMBER})

    request = transport.call_args.kwargs
    assert request["url"] == "https://abcdef.sentinelone.net/web/api/v2.1/unifiedalerts/graphql"
    assert request["headers"] == {"Authorization": "Bearer 1234567890"}
    search, read = (call.args[0].loc.source.body for call in execute.await_args_list)
    assert 'fieldId: "externalId"' in search
    assert "alertWithRawIndicators(id: $id)" in read


def test_id_of_the_alert_needs_no_search(action, execute):
    execute.side_effect = [TABLE]

    assert len(action.run({"alert_id": ALERT_ID})["rows"]) == 2
    assert sent(execute) == [{"id": ALERT_ID}]


@pytest.mark.parametrize(
    ("alert_id", "answers"),
    [
        (NUMBER, [{"alerts": {"edges": []}}]),
        (NUMBER, [FOUND, {"alertWithRawIndicators": None}]),
        (ALERT_ID, [{"alertWithRawIndicators": None}]),
    ],
)
def test_unknown_alert(action, execute, alert_id, answers):
    execute.side_effect = answers

    assert action.run({"alert_id": alert_id}) is None
    assert action.error_message == f"The alert {alert_id} was not found"


@pytest.mark.parametrize(
    "raw",
    [
        None,
        [],
        [{"raw_data": '{"type": "Other"}'}, {"message": "no raw data"}],
        [{"raw_data": 'Dec 28 14:01:00 fw01 message="ScheduledRuleResult"'}],
        [{"raw_data": '["ScheduledRuleResult"]'}],
        [{"raw_data": '{"type": "Other", "message": "ScheduledRuleResult"}'}],
    ],
)
def test_alert_without_a_table(action, execute, raw):
    execute.side_effect = [{"alertWithRawIndicators": {"rawIndicators": raw}}]

    assert action.run({"alert_id": ALERT_ID}) == {"rows": [], "is_truncated": False}
    assert action.error_message is None


@pytest.mark.parametrize(
    "response",
    [
        # The type comes after the rows, so a table that was cut off does not have it
        {"alertWithRawIndicators": {"rawIndicators": [{"raw_data": '{"is_per_row_alert": false, "table": {"c'}]}},
        # The SDK cannot send NaN to the platform
        answer((["ratio"], [[float("nan")]], False)),
        answer((["src_ip"], [["192.0.2.1", 3]], False)),
    ],
)
def test_damaged_table_is_an_error(action, execute, response):
    execute.side_effect = [response]

    with pytest.raises(ValueError):
        action.run({"alert_id": ALERT_ID})


def test_space_before_the_table(action, execute):
    response = answer((["logins"], [[3]], False))
    indicator = response["alertWithRawIndicators"]["rawIndicators"][0]
    indicator["raw_data"] = f"\n {indicator['raw_data']}"
    execute.side_effect = [response]

    assert action.run({"alert_id": ALERT_ID})["rows"] == [{"logins": 3}]


def test_several_tables_and_large_numbers(action, execute):
    execute.side_effect = [answer((["hour"], [["1798462800000000000"]], True), (["hour"], [["2"]], False))]

    assert action.run({"alert_id": ALERT_ID}) == {
        "rows": [{"hour": "1798462800000000000"}, {"hour": "2"}],
        "is_truncated": True,
    }


@pytest.mark.parametrize(
    ("failure", "text"),
    [
        (TransportServerError("401, message='Unauthorized'", 401), "Authentication failed"),
        (TransportQueryError("{'title': 'Authentication Failed'}"), "Authentication Failed"),
        (TransportQueryError(f"{{'message': 'Alert with ID {ALERT_ID} not found'}}"), "not found"),
        (TimeoutError(), "TimeoutError"),
        (aiohttp.ServerDisconnectedError(), "Server disconnected"),
    ],
)
def test_refused_or_failed_request(action, execute, failure, text):
    execute.side_effect = failure

    assert action.run({"alert_id": ALERT_ID}) is None
    assert text in action.error_message


def test_descriptor_keeps_the_number_as_text():
    descriptor = json.loads((Path(__file__).parents[2] / "action_get_scheduled_rule_results.json").read_text())

    assert descriptor["docker_parameters"] == "sentinelone_singularity_get_scheduled_rule_results"
    # With any other type the playbook would turn the digits into a number
    assert descriptor["arguments"]["properties"]["alert_id"]["type"] == "string"
