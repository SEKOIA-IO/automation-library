from unittest.mock import patch

import pytest

from opencti_modules.action_get_attack_pattern import GetAttackPatternByMitreId
from opencti_modules.action_get_entity import GetEntityByNameOrAlias
from opencti_modules.action_observables import GetObservableExactMatch, detect_match_key
from opencti_modules.attributes import ATTACK_PATTERN_ATTRIBUTES, SCO_ATTRIBUTES, SDO_ATTRIBUTES
from tests.conftest import GRAPHQL_URL, connection, external_references, meta


def variables(request) -> dict:
    return request.json()["variables"]


def filter_values(request) -> list[tuple[str, list]]:
    return [(f["key"], f["values"]) for f in variables(request)["filters"]["filters"]]


# ---------------------------------------------------------------- Get attack pattern by MITRE ID

ATTACK_PATTERN = meta(
    {
        "id": "ap-1",
        "standard_id": "attack-pattern--1",
        "entity_type": "Attack-Pattern",
        "name": "PowerShell",
        "x_mitre_id": "T1059.001",
        "x_mitre_platforms": ["Windows"],
        "killChainPhases": [
            {"id": "kc-1", "kill_chain_name": "mitre-attack", "phase_name": "execution", "x_opencti_order": 4}
        ],
        "externalReferences": external_references(
            {
                "id": "ref-1",
                "source_name": "mitre-attack",
                "url": "https://attack.mitre.org",
                "external_id": "T1059.001",
            }
        ),
    }
)


def test_get_attack_pattern_found(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("attackPatterns", [ATTACK_PATTERN]))
    action = make_action(GetAttackPatternByMitreId)

    with patch.object(action.client.attack_pattern, "list", wraps=action.client.attack_pattern.list) as list_method:
        result = action.run({"mitre_id": " t1059.001 "})

    list_method.assert_called_once_with(
        filters={
            "mode": "and",
            "filters": [{"key": "x_mitre_id", "values": ["T1059.001"]}, {"key": "revoked", "values": ["false"]}],
            "filterGroups": [],
        },
        first=1,
        orderBy="modified",
        orderMode="desc",
        customAttributes=ATTACK_PATTERN_ATTRIBUTES,
    )
    assert requests_mock.call_count == 1
    assert result["found"] is True
    assert result["x_mitre_id"] == "T1059.001"
    assert result["killChainPhases"][0]["phase_name"] == "execution"
    assert result["killChainPhasesIds"] == ["kc-1"]
    assert result["externalReferencesIds"] == ["ref-1"]
    assert "customFieldValues" not in requests_mock.last_request.json()["query"]


def test_get_attack_pattern_include_revoked(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("attackPatterns", [ATTACK_PATTERN]))
    make_action(GetAttackPatternByMitreId).run({"mitre_id": "T1059", "include_revoked": True})
    assert filter_values(requests_mock.last_request) == [("x_mitre_id", ["T1059"])]


def test_get_attack_pattern_not_found(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("attackPatterns", []))
    assert make_action(GetAttackPatternByMitreId).run({"mitre_id": "T9999"}) == {"found": False}


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({}, "mitre_id is required"),
        ({"mitre_id": "TA0002"}, "Invalid MITRE technique ID"),
        ({"mitre_id": "T1059.1"}, "Invalid MITRE technique ID"),
        ({"mitre_id": "1059"}, "Invalid MITRE technique ID"),
        ({"mitre_id": "T1059", "include_revoked": 1}, "include_revoked must be a boolean"),
    ],
)
def test_get_attack_pattern_invalid_arguments(make_action, requests_mock, arguments, message):
    action = make_action(GetAttackPatternByMitreId)
    assert action.run(arguments) is None
    assert action.error.call_args.args[0].startswith(message)
    assert requests_mock.call_count == 0


# ---------------------------------------------------------------- Get entity by name or alias


def sdo(**fields) -> dict:
    return meta(
        {
            "id": "sdo-1",
            "standard_id": "intrusion-set--1",
            "entity_type": "Intrusion-Set",
            "parent_types": ["Stix-Domain-Object"],
            "representative": {"main": "Example Group", "secondary": None},
            "externalReferences": external_references(),
            **fields,
        }
    )


EMPTY_SDO = connection("stixDomainObjects", [])


def test_get_entity_found_on_name(make_action, requests_mock):
    entity = sdo(name="Example Group", aliases=["EXG"])
    requests_mock.post(GRAPHQL_URL, json=connection("stixDomainObjects", [entity]))
    action = make_action(GetEntityByNameOrAlias)

    with patch.object(
        action.client.stix_domain_object,
        "get_by_stix_id_or_name",
        wraps=action.client.stix_domain_object.get_by_stix_id_or_name,
    ) as get_method:
        result = action.run({"name": " example group ", "types": ["Intrusion-Set", "Threat-Actor-Group"]})

    get_method.assert_called_once_with(
        name="example group",
        types=["Intrusion-Set", "Threat-Actor-Group"],
        fieldName="aliases",
        customAttributes=SDO_ATTRIBUTES,
    )
    assert requests_mock.call_count == 1
    request = requests_mock.last_request
    assert filter_values(request) == [("name", ["example group"])]
    assert variables(request)["types"] == ["Intrusion-Set", "Threat-Actor-Group"]
    assert result["found"] is True
    assert result["matched_on"] == "name"
    assert result["aliases"] == ["EXG"]
    assert result["createdById"] == "author-1"


def test_get_entity_found_on_aliases(make_action, requests_mock):
    entity = sdo(name="Example Group", aliases=["EXG"])
    requests_mock.post(GRAPHQL_URL, [{"json": EMPTY_SDO}, {"json": connection("stixDomainObjects", [entity])}])
    result = make_action(GetEntityByNameOrAlias).run({"name": "exg"})

    assert requests_mock.call_count == 2
    assert filter_values(requests_mock.request_history[1]) == [("aliases", ["exg"])]
    assert result["matched_on"] == "aliases"
    assert result["name"] == "Example Group"


def test_get_entity_found_on_x_opencti_aliases(make_action, requests_mock):
    entity = sdo(entity_type="Organization", name="Example CERT", x_opencti_aliases=["EXCERT"], identity_class="class")
    requests_mock.post(
        GRAPHQL_URL,
        [{"json": EMPTY_SDO}, {"json": EMPTY_SDO}, {"json": connection("stixDomainObjects", [entity])}],
    )
    action = make_action(GetEntityByNameOrAlias)

    with patch.object(
        action.client.stix_domain_object, "read", wraps=action.client.stix_domain_object.read
    ) as read_method:
        result = action.run({"name": "EXCERT", "types": ["Organization"]})

    assert requests_mock.call_count == 3
    read_method.assert_called_with(
        types=["Organization"],
        filters={"mode": "and", "filters": [{"key": "x_opencti_aliases", "values": ["EXCERT"]}], "filterGroups": []},
        customAttributes=SDO_ATTRIBUTES,
    )
    assert result["found"] is True
    assert result["matched_on"] == "x_opencti_aliases"
    assert result["x_opencti_aliases"] == ["EXCERT"]


def test_get_entity_any_sdo_type(make_action, requests_mock):
    """Types outside the historical list (Report, Grouping, Case-*...) are accepted and come back named."""
    report = sdo(
        id="report-1",
        standard_id="report--1",
        entity_type="Report",
        representative={"main": "Example campaign", "secondary": None},
        name="Example campaign",
        description="Campaign report",
        report_types=["threat-report"],
        published="2026-10-20T00:00:00.000Z",
    )
    requests_mock.post(GRAPHQL_URL, json=connection("stixDomainObjects", [report]))
    result = make_action(GetEntityByNameOrAlias).run({"name": "EXAMPLE CAMPAIGN", "types": ["Report"]})

    request = requests_mock.last_request
    assert variables(request)["types"] == ["Report"]
    assert "... on Report { name description report_types published }" in request.json()["query"]
    assert result["found"] is True
    assert result["matched_on"] == "name"
    assert (result["entity_type"], result["name"], result["report_types"]) == (
        "Report",
        "Example campaign",
        ["threat-report"],
    )


def test_get_entity_matched_on_uses_the_representative_name(make_action, requests_mock):
    # Without `name` in the answer (e.g. a type whose fragment lacks it), matched_on still says "name"
    entity = sdo(entity_type="Case-Incident", representative={"main": "Example Group", "secondary": None})
    requests_mock.post(GRAPHQL_URL, json=connection("stixDomainObjects", [entity]))
    result = make_action(GetEntityByNameOrAlias).run({"name": "example group"})
    assert result["matched_on"] == "name"


def test_get_entity_not_found(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=EMPTY_SDO)
    assert make_action(GetEntityByNameOrAlias).run({"name": "nothing"}) == {"found": False}
    assert requests_mock.call_count == 3


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({}, "name is required"),
        ({"name": ""}, "name is required"),
        ({"name": "x", "types": "Malware"}, "types must be a list of non-empty strings"),
    ],
)
def test_get_entity_invalid_arguments(make_action, requests_mock, arguments, message):
    action = make_action(GetEntityByNameOrAlias)
    assert action.run(arguments) is None
    action.error.assert_called_once_with(message)
    assert requests_mock.call_count == 0


# ---------------------------------------------------------------- Get observable exact match

SHA256 = "a" * 64
FILE = meta(
    {
        "id": "file-1",
        "standard_id": "file--1",
        "entity_type": "StixFile",
        "observable_value": SHA256,
        "x_opencti_score": 90,
        "name": "example.dll",
        "hashes": [{"algorithm": "SHA-256", "hash": SHA256}],
        "externalReferences": external_references(),
        "indicators": {"edges": [{"node": {"id": "ind-1", "name": SHA256, "pattern_type": "stix"}}]},
    }
)


def test_get_observable_found(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("stixCyberObservables", [FILE]))
    action = make_action(GetObservableExactMatch)

    with patch.object(
        action.client.stix_cyber_observable, "read", wraps=action.client.stix_cyber_observable.read
    ) as read_method:
        result = action.run({"value": f" {SHA256.upper()} ", "observable_types": ["StixFile"]})

    read_method.assert_called_once_with(
        filters={
            "mode": "and",
            "filters": [
                {"key": "hashes.SHA-256", "values": [SHA256.upper()]},
                {"key": "entity_type", "values": ["StixFile"], "operator": "eq", "mode": "or"},
            ],
            "filterGroups": [],
        },
        customAttributes=SCO_ATTRIBUTES,
    )
    assert requests_mock.call_count == 1
    assert result["found"] is True
    assert result["observable_value"] == SHA256
    assert result["indicatorsIds"] == ["ind-1"]
    assert result["objectLabelIds"] == ["label-1"]
    assert "observable" not in result


def test_get_observable_returns_first_match_only(make_action, requests_mock):
    other = {**FILE, "id": "file-2"}
    requests_mock.post(GRAPHQL_URL, json=connection("stixCyberObservables", [FILE, other]))
    result = make_action(GetObservableExactMatch).run({"value": SHA256})
    assert result["id"] == "file-1"


def test_get_observable_not_found(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("stixCyberObservables", []))
    assert make_action(GetObservableExactMatch).run({"value": "198.51.100.7"}) == {"found": False}
    assert filter_values(requests_mock.last_request) == [("value", ["198.51.100.7"])]


def test_get_observable_explicit_match_key(make_action, requests_mock):
    requests_mock.post(GRAPHQL_URL, json=connection("stixCyberObservables", []))
    make_action(GetObservableExactMatch).run({"value": "example.dll", "match_key": "name"})
    assert filter_values(requests_mock.last_request) == [("name", ["example.dll"])]


@pytest.mark.parametrize(
    ("arguments", "key", "value"),
    [
        ({"value": "64496", "match_key": "number"}, "number", "64496"),  # Autonomous-System
        ({"value": "jdoe", "match_key": " account_login "}, "account_login", "jdoe"),  # User-Account
        ({"value": "C:\\Temp", "match_key": "path"}, "path", "C:\\Temp"),  # Directory
        ({"value": "198.51.100.7", "match_key": "  "}, "value", "198.51.100.7"),  # blank: auto
    ],
)
def test_get_observable_any_match_key(make_action, requests_mock, arguments, key, value):
    requests_mock.post(GRAPHQL_URL, json=connection("stixCyberObservables", []))
    assert make_action(GetObservableExactMatch).run(arguments) == {"found": False}
    assert filter_values(requests_mock.last_request) == [(key, [value])]


@pytest.mark.parametrize(
    ("value", "key"),
    [
        ("d41d8cd98f00b204e9800998ecf8427e", "hashes.MD5"),
        ("da39a3ee5e6b4b0d3255bfef95601890afd80709", "hashes.SHA-1"),
        ("E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855", "hashes.SHA-256"),
        ("f" * 128, "hashes.SHA-512"),
        ("198.51.100.7", "value"),
        ("example.com", "value"),
        ("abcdef", "value"),
        ("g" * 32, "value"),
    ],
)
def test_detect_match_key(value, key):
    assert detect_match_key(value) == key


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({}, "value is required"),
        ({"value": "x", "match_key": 1}, "match_key must be a string"),
        ({"value": "x", "observable_types": [""]}, "observable_types must be a list of non-empty strings"),
    ],
)
def test_get_observable_invalid_arguments(make_action, requests_mock, arguments, message):
    action = make_action(GetObservableExactMatch)
    assert action.run(arguments) is None
    assert action.error.call_args.args[0].startswith(message)
    assert requests_mock.call_count == 0
