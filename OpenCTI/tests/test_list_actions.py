import json
from unittest.mock import patch

import pytest

from opencti_modules.action_list_indicators import ListIndicators
from opencti_modules.action_list_marking_definitions import ListMarkingDefinitions
from opencti_modules.action_list_reports import ListReports
from opencti_modules.action_observables import SearchObservables
from opencti_modules.attributes import (
    ALLOWED_MARKING_ATTRIBUTES,
    INDICATOR_ATTRIBUTES,
    MARKING_ATTRIBUTES,
    REPORT_ATTRIBUTES,
    SCO_ATTRIBUTES,
)
from opencti_modules.filters import INVALID_FILTERS_MESSAGE
from tests.conftest import (
    GRAPHQL_URL,
    TOKEN,
    allowed_markings,
    connection,
    external_references,
    is_allowed_markings_query,
    meta,
)

USER_FILTERS = {
    "mode": "or",
    "filters": [{"key": "objectLabel", "values": ["label-1"]}],
    "filterGroups": [],
}
REVOKED = {"key": "revoked", "values": ["false"], "operator": "eq"}
LIST_KEYS = {"items", "total", "has_more", "next_cursor"}


def indicator(i: int) -> dict:
    return meta(
        {
            "id": f"id-{i}",
            "standard_id": f"indicator--{i}",
            "entity_type": "Indicator",
            "name": f"198.51.100.{i}",
            "pattern_type": "stix",
            "pattern": f"[ipv4-addr:value = '198.51.100.{i}']",
            "x_opencti_score": 80,
            "revoked": False,
        }
    )


def variables(request) -> dict:
    return request.json()["variables"]


# ---------------------------------------------------------------- List indicators


def test_list_indicators_success(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("indicators", [indicator(1), indicator(2)], total=2))
    action = make_action(ListIndicators)

    with patch.object(action.client.indicator, "list", wraps=action.client.indicator.list) as list_method:
        result = action.run({})

    assert set(result) == LIST_KEYS
    assert result["total"] == 2
    assert result["has_more"] is False
    assert result["next_cursor"] is None
    item = result["items"][0]
    # pycti post-processing kept unchanged
    assert item["objectMarkingIds"] == ["marking-1"]
    assert item["objectLabelIds"] == ["label-1"]
    assert item["createdById"] == "author-1"
    assert item["x_opencti_score"] == 80

    list_method.assert_called_once_with(
        first=100,
        after=None,
        withPagination=True,
        filters={"mode": "and", "filters": [REVOKED], "filterGroups": []},
        search=None,
        orderBy="created_at",
        orderMode="desc",
        customAttributes=INDICATOR_ATTRIBUTES,
    )
    request = requests_mock.last_request
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert "SekoiaIO/1.0.0" in request.headers["User-Agent"]
    assert "query Indicators" in request.json()["query"]
    assert variables(request)["toStix"] is False
    action.error.assert_not_called()


def test_list_indicators_filters_from_arguments(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("indicators", []))
    action = make_action(ListIndicators)
    result = action.run(
        {
            "search": " evil ",
            "pattern_types": ["stix", "yara"],
            "main_observable_types": ["IPv4-Addr"],
            "min_score": 50,
            "created_after": "2026-10-01T00:00:00Z",
            "include_revoked": True,
            "filters": USER_FILTERS,
            "order_by": "x_opencti_score",
            "order_mode": "asc",
            "limit": 10,
            "after": "cursor-a",
        }
    )

    assert result == {"items": [], "total": 0, "has_more": False, "next_cursor": None}
    sent = variables(requests_mock.last_request)
    assert sent["filters"] == {
        "mode": "and",
        "filters": [
            {"key": "pattern_type", "values": ["stix", "yara"], "operator": "eq", "mode": "or"},
            {"key": "x_opencti_main_observable_type", "values": ["IPv4-Addr"], "operator": "eq", "mode": "or"},
            {"key": "x_opencti_score", "values": ["50"], "operator": "gte"},
            {"key": "created_at", "values": ["2026-10-01T00:00:00Z"], "operator": "gte"},
        ],
        "filterGroups": [USER_FILTERS],
    }
    assert sent["search"] == "evil"
    assert sent["first"] == 10
    assert sent["after"] == "cursor-a"
    assert sent["orderBy"] == "x_opencti_score"
    assert sent["orderMode"] == "asc"


def test_list_indicators_no_filter_when_everything_empty(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("indicators", []))
    make_action(ListIndicators).run({"include_revoked": True, "pattern_types": []})
    assert variables(requests_mock.last_request)["filters"] is None


def test_list_indicators_pagination_two_pages(make_action, requests_mock):
    requests_mock.post(
        GRAPHQL_URL,
        [
            {"json": connection("indicators", [indicator(i) for i in range(500)], True, "c500", 2345)},
            {"json": connection("indicators", [indicator(i) for i in range(500, 600)], True, "c600", 2345)},
        ],
    )
    result = make_action(ListIndicators).run({"limit": 600, "after": "c0"})

    assert requests_mock.call_count == 2
    first, second = (variables(r) for r in requests_mock.request_history)
    assert (first["first"], first["after"]) == (500, "c0")
    assert (second["first"], second["after"]) == (100, "c500")
    assert len(result["items"]) == 600
    assert result["total"] == 2345
    assert result["has_more"] is True
    assert result["next_cursor"] == "c600"


def test_list_indicators_last_page(make_action, requests_mock):
    requests_mock.post(
        GRAPHQL_URL,
        [
            {"json": connection("indicators", [indicator(i) for i in range(500)], True, "c500", 520)},
            {"json": connection("indicators", [indicator(i) for i in range(500, 520)], False, "c520", 520)},
        ],
    )
    result = make_action(ListIndicators).run({"limit": 1000})
    assert len(result["items"]) == 520
    assert result["has_more"] is False
    assert result["next_cursor"] is None


def test_list_indicators_stops_on_empty_page(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("indicators", [], True, "c0", 10))
    result = make_action(ListIndicators).run({})
    assert requests_mock.call_count == 1
    assert result == {"items": [], "total": 10, "has_more": False, "next_cursor": None}


def test_list_indicators_no_end_cursor(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("indicators", [indicator(1)], True, None, 10))
    result = make_action(ListIndicators).run({})
    assert result["has_more"] is False
    assert result["next_cursor"] is None


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"limit": 0}, "limit must be between 1 and 1000"),
        ({"limit": 1001}, "limit must be between 1 and 1000"),
        ({"limit": "ten"}, "limit must be between 1 and 1000"),
        ({"limit": True}, "limit must be between 1 and 1000"),
        ({"limit": 1.5}, "limit must be between 1 and 1000"),
        ({"min_score": 101}, "min_score must be an integer between 0 and 100"),
        ({"min_score": "50"}, "min_score must be an integer between 0 and 100"),
        ({"order_by": "score"}, "order_by must be one of"),
        ({"order_mode": "up"}, "order_mode must be one of asc, desc"),
        ({"created_after": "yesterday"}, "created_after must be an ISO 8601 date-time"),
        ({"include_revoked": "yes"}, "include_revoked must be a boolean"),
        ({"pattern_types": "stix"}, "pattern_types must be a list of non-empty strings"),
        ({"pattern_types": [""]}, "pattern_types must be a list of non-empty strings"),
        ({"search": 42}, "search must be a string"),
        ({"filters": {"filters": []}}, INVALID_FILTERS_MESSAGE),
        ({"filters": {"mode": "xor", "filters": [], "filterGroups": []}}, INVALID_FILTERS_MESSAGE),
        ({"filters": {"mode": "and", "filters": {}, "filterGroups": []}}, INVALID_FILTERS_MESSAGE),
        ({"filters": {"mode": "and", "filters": []}}, INVALID_FILTERS_MESSAGE),
        ({"filters": json.dumps(USER_FILTERS)}, INVALID_FILTERS_MESSAGE),
    ],
)
def test_list_indicators_invalid_arguments(make_action, requests_mock, arguments, message):
    action = make_action(ListIndicators)
    assert action.run(arguments) is None
    assert action.error.call_args.args[0].startswith(message)
    assert requests_mock.call_count == 0


# ---------------------------------------------------------------- List reports


def report(i: int) -> dict:
    return meta(
        {
            "id": f"report-{i}",
            "entity_type": "Report",
            "name": f"Report {i}",
            "published": "2026-10-20T00:00:00.000Z",
            "report_types": ["threat-report"],
            "externalReferences": external_references(
                {"id": "ref-1", "source_name": "Example CERT", "url": "https://cert.example.com", "external_id": None}
            ),
        }
    )


def test_list_reports_success(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("reports", [report(1)], total=12, has_next=True))
    action = make_action(ListReports)

    with patch.object(action.client.report, "list", wraps=action.client.report.list) as list_method:
        result = action.run({"limit": 1})

    list_method.assert_called_once_with(
        first=1,
        after=None,
        withPagination=True,
        filters=None,
        search=None,
        orderBy="published",
        orderMode="desc",
        customAttributes=REPORT_ATTRIBUTES,
    )
    assert "objects" not in requests_mock.last_request.json()["query"]
    assert result["total"] == 12
    assert result["has_more"] is True
    assert result["next_cursor"] == "cursor-1"
    item = result["items"][0]
    assert item["externalReferences"][0]["url"] == "https://cert.example.com"
    assert item["externalReferencesIds"] == ["ref-1"]


def test_list_reports_filters_from_arguments(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("reports", []))
    make_action(ListReports).run(
        {
            "search": "energy",
            "report_types": ["threat-report"],
            "published_after": "2026-10-01T00:00:00Z",
            "published_before": "2026-11-01T00:00:00+00:00",
            "filters": USER_FILTERS,
            "order_by": "name",
            "order_mode": "asc",
            "after": "cursor-a",
        }
    )
    sent = variables(requests_mock.last_request)
    assert sent["filters"] == {
        "mode": "and",
        "filters": [
            {"key": "report_types", "values": ["threat-report"], "operator": "eq", "mode": "or"},
            {"key": "published", "values": ["2026-10-01T00:00:00Z"], "operator": "gte"},
            {"key": "published", "values": ["2026-11-01T00:00:00+00:00"], "operator": "lte"},
        ],
        "filterGroups": [USER_FILTERS],
    }
    assert (sent["search"], sent["orderBy"], sent["orderMode"], sent["after"]) == ("energy", "name", "asc", "cursor-a")


@pytest.mark.parametrize(
    "arguments",
    [{"limit": 5000}, {"order_by": "confidence"}, {"published_before": "nope"}, {"filters": []}],
)
def test_list_reports_invalid_arguments(make_action, requests_mock, arguments):
    action = make_action(ListReports)
    assert action.run(arguments) is None
    action.error.assert_called_once()
    assert requests_mock.call_count == 0


def group(filters=None, groups=None, mode="and") -> dict:
    return {"mode": mode, "filters": filters or [], "filterGroups": groups or []}


@pytest.mark.parametrize(
    "filters",
    [
        group(mode=["and"]),  # unhashable: must not raise TypeError
        group(mode={"or": 1}),  # mode not a string
        group(filters=["objectLabel"]),  # filter not an object
        group(filters=[{"values": ["x"]}]),  # invalid key
        group(filters=[{"key": "", "values": ["x"]}]),  # invalid key
        group(filters=[{"key": [], "values": ["x"]}]),  # invalid key
        group(filters=[{"key": ["name", 1], "values": ["x"]}]),  # invalid key
        group(filters=[{"key": "name", "values": "x"}]),  # values not a list
        group(filters=[{"key": "name", "values": ["x"], "operator": 1}]),  # operator not a string
        group(filters=[{"key": "name", "values": ["x"], "mode": ["or"]}]),  # filter mode not a string
        group(filters=[{"key": "name", "values": ["x"], "op": "eq"}]),  # unknown field
        group(groups=["nested"]),  # nested group not an object
        group(groups=[group(mode="xor")]),  # nested group: unknown mode
        group(groups=[group(groups=[group(filters=[{"key": "name"}])])]),  # 3rd level: no values
    ],
)
def test_invalid_nested_filters_are_rejected_before_any_request(make_action, requests_mock, filters):
    action = make_action(ListIndicators)
    assert action.run({"filters": filters}) is None
    action.error.assert_called_once_with(INVALID_FILTERS_MESSAGE)
    assert requests_mock.call_count == 0


def test_too_deep_filter_groups_are_rejected(make_action, requests_mock):
    filters = group()
    for _ in range(10):
        filters = group(groups=[filters])
    action = make_action(ListIndicators)
    assert action.run({"filters": filters}) is None
    action.error.assert_called_once_with(INVALID_FILTERS_MESSAGE)
    assert requests_mock.call_count == 0


def test_valid_nested_filters_are_sent_unchanged(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("indicators", []))
    filters = group(
        filters=[{"key": ["name", "description"], "values": ["x"], "operator": "search", "mode": "or"}],
        groups=[group(filters=[{"key": "confidence", "values": [50], "operator": "gte"}], mode="or")],
    )
    assert make_action(ListIndicators).run({"filters": filters}) is not None
    assert variables(requests_mock.last_request)["filters"]["filterGroups"] == [filters]


# ---------------------------------------------------------------- List marking definitions


def marking(i: int, definition_type: str = "TLP") -> dict:
    return {
        "id": f"marking-{i}",
        "standard_id": f"marking-definition--{i}",
        "entity_type": "Marking-Definition",
        "definition_type": definition_type,
        "definition": f"{definition_type}:{i}",
        "x_opencti_order": i,
        "x_opencti_color": "#ffc000",
    }


ALLOWED_IDS = ["marking-1", "marking-2"]
ALLOWED_FILTER = {"key": "id", "values": ALLOWED_IDS, "operator": "eq", "mode": "or"}


def mock_allowed_markings(requests_mock, ids: list[str]) -> None:
    """Registered last: requests_mock tries it before the list responses."""
    requests_mock.post(GRAPHQL_URL, json=allowed_markings(ids), additional_matcher=is_allowed_markings_query)


def list_requests(requests_mock) -> list:
    return [r for r in requests_mock.request_history if not is_allowed_markings_query(r)]


def test_list_marking_definitions_success(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("markingDefinitions", [marking(1), marking(2)], total=2))
    mock_allowed_markings(requests_mock, ALLOWED_IDS)
    action = make_action(ListMarkingDefinitions)

    with (
        patch.object(action.client.user, "me", wraps=action.client.user.me) as me_method,
        patch.object(
            action.client.marking_definition, "list", wraps=action.client.marking_definition.list
        ) as list_method,
    ):
        result = action.run({})

    me_method.assert_called_once_with(customAttributes=ALLOWED_MARKING_ATTRIBUTES)

    list_method.assert_called_once_with(
        first=500,
        after=None,
        withPagination=True,
        filters={"mode": "and", "filters": [ALLOWED_FILTER], "filterGroups": []},
        orderBy="definition_type",
        orderMode="asc",
        customAttributes=MARKING_ATTRIBUTES,
    )
    assert is_allowed_markings_query(requests_mock.request_history[0])
    assert set(result) == LIST_KEYS
    assert [m["definition"] for m in result["items"]] == ["TLP:1", "TLP:2"]
    assert result["total"] == 2


def test_list_marking_definitions_types_and_limit(make_action, requests_mock):
    requests_mock.post(
        GRAPHQL_URL,
        [
            {"json": connection("markingDefinitions", [marking(i) for i in range(500)], True, "c500", 700)},
            {"json": connection("markingDefinitions", [marking(i) for i in range(500, 600)], True, "c600", 700)},
        ],
    )
    mock_allowed_markings(requests_mock, ALLOWED_IDS)
    result = make_action(ListMarkingDefinitions).run({"definition_types": ["TLP", "PAP"], "limit": 600})

    first, second = (variables(r) for r in list_requests(requests_mock))
    assert first["filters"] == {
        "mode": "and",
        "filters": [
            ALLOWED_FILTER,
            {"key": "definition_type", "values": ["TLP", "PAP"], "operator": "eq", "mode": "or"},
        ],
        "filterGroups": [],
    }
    assert second["filters"] == first["filters"]
    assert (second["first"], second["after"]) == (100, "c500")
    assert result["has_more"] is True
    assert result["next_cursor"] == "c600"


def test_list_marking_definitions_resumes_from_after(make_action, requests_mock):
    requests_mock.post(
        GRAPHQL_URL,
        [
            {"json": connection("markingDefinitions", [marking(i) for i in range(500, 1000)], True, "c1000", 1200)},
            {"json": connection("markingDefinitions", [marking(i) for i in range(1000, 1200)], False, "c1200", 1200)},
        ],
    )
    mock_allowed_markings(requests_mock, ALLOWED_IDS)
    result = make_action(ListMarkingDefinitions).run({"limit": 1000, "after": "c500"})

    first, second = (variables(r) for r in list_requests(requests_mock))
    assert (first["first"], first["after"]) == (500, "c500")
    assert (second["first"], second["after"]) == (500, "c1000")
    assert first["filters"]["filters"] == [ALLOWED_FILTER]  # a resumed run stays restricted
    assert result["items"][0]["id"] == "marking-500"
    assert len(result["items"]) == 700
    assert (result["has_more"], result["next_cursor"]) == (False, None)


def test_list_marking_definitions_invalid_after(make_action, requests_mock):
    action = make_action(ListMarkingDefinitions)
    assert action.run({"after": 1}) is None
    action.error.assert_called_once_with("after must be a string")
    assert requests_mock.call_count == 0


@pytest.mark.parametrize(
    "body",
    [
        allowed_markings([]),
        {"data": {"me": {"allowed_marking": None}}},
        {"data": {"me": None}},
        {"data": None},
        {"data": {"me": {"allowed_marking": [{"id": None}, "junk"]}}},
    ],
)
def test_list_marking_definitions_without_allowed_marking_lists_nothing(make_action, requests_mock, body):
    requests_mock.post(GRAPHQL_URL, json=body)
    result = make_action(ListMarkingDefinitions).run({})

    assert result == {"items": [], "total": 0, "has_more": False, "next_cursor": None}
    assert requests_mock.call_count == 1  # only the allowed markings query, never an unrestricted listing


def test_list_marking_definitions_invalid_limit(make_action, requests_mock):
    action = make_action(ListMarkingDefinitions)
    assert action.run({"limit": 1001}) is None
    action.error.assert_called_once_with("limit must be between 1 and 1000")


# ---------------------------------------------------------------- Search observables


def observable(i: int) -> dict:
    return meta(
        {
            "id": f"obs-{i}",
            "entity_type": "IPv4-Addr",
            "observable_value": f"198.51.100.{i}",
            "x_opencti_score": 50,
            "externalReferences": external_references(),
            "indicators": {"edges": [{"node": {"id": "ind-1", "name": "ind", "pattern_type": "stix"}}]},
        }
    )


def test_search_observables_success(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("stixCyberObservables", [observable(1), observable(2)], total=2))
    action = make_action(SearchObservables)

    with patch.object(
        action.client.stix_cyber_observable, "list", wraps=action.client.stix_cyber_observable.list
    ) as list_method:
        result = action.run({"search": " 198.51.100 ", "observable_types": ["IPv4-Addr"]})

    list_method.assert_called_once_with(
        first=100,
        after=None,
        withPagination=True,
        types=["IPv4-Addr"],
        filters=None,
        search="198.51.100",
        orderBy="_score",
        orderMode="desc",
        customAttributes=SCO_ATTRIBUTES,
    )
    assert set(result) == LIST_KEYS
    assert len(result["items"]) == 2
    assert result["items"][0]["indicatorsIds"] == ["ind-1"]
    assert result["items"][0]["indicators"][0]["pattern_type"] == "stix"


def test_search_observables_filters_and_cursor(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("stixCyberObservables", [observable(1)], True, "c1", 50))
    result = make_action(SearchObservables).run({"search": "evil", "filters": USER_FILTERS, "limit": 1, "after": "c0"})
    sent = variables(requests_mock.last_request)
    assert sent["filters"] == {"mode": "and", "filters": [], "filterGroups": [USER_FILTERS]}
    assert sent["types"] is None
    assert (sent["first"], sent["after"]) == (1, "c0")
    assert result == {"items": result["items"], "total": 50, "has_more": True, "next_cursor": "c1"}


def test_search_observables_empty(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("stixCyberObservables", []))
    assert make_action(SearchObservables).run({"search": "nothing"}) == {
        "items": [],
        "total": 0,
        "has_more": False,
        "next_cursor": None,
    }


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({}, "search is required"),
        ({"search": "  "}, "search is required"),
        ({"search": "x", "observable_types": [1]}, "observable_types must be a list of non-empty strings"),
        ({"search": "x", "filters": {"mode": "and"}}, INVALID_FILTERS_MESSAGE),
    ],
)
def test_search_observables_invalid_arguments(make_action, requests_mock, arguments, message):
    action = make_action(SearchObservables)
    assert action.run(arguments) is None
    action.error.assert_called_once_with(message)
    assert requests_mock.call_count == 0
