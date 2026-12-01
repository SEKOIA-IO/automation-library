"""The attribute sets of attributes.py are the results contract: the descriptors must declare exactly their fields."""

import json
import re
from pathlib import Path

import pytest

from opencti_modules import attributes

ROOT = Path(__file__).resolve().parents[1]
# Fields pycti adds to every processed object (process_multiple_fields)
PYCTI_ID_FIELDS = {
    "createdBy": "createdById",
    "objectMarking": "objectMarkingIds",
    "objectLabel": "objectLabelIds",
    "externalReferences": "externalReferencesIds",
    "killChainPhases": "killChainPhasesIds",
    "indicators": "indicatorsIds",
}
ACTIONS = {
    "list_indicators": attributes.INDICATOR_ATTRIBUTES,
    "list_reports": attributes.REPORT_ATTRIBUTES,
    "list_marking_definitions": attributes.MARKING_ATTRIBUTES,
    "search_observables": attributes.SCO_ATTRIBUTES,
    "get_attack_pattern_by_mitre_id": attributes.ATTACK_PATTERN_ATTRIBUTES,
    "get_entity_by_name_or_alias": attributes.SDO_ATTRIBUTES,
    "get_observable_exact_match": attributes.SCO_ATTRIBUTES,
}


def top_fields(selection: str) -> set[str]:
    """Top-level field names of a GraphQL selection; `... on Type { }` fragments are transparent."""
    tokens = re.findall(r"\.\.\.\s*on\s+\w+\s*\{|[A-Za-z_]\w*|[{}()]", selection)
    fields: set[str] = set()
    depth, braces, index = 0, [], 0
    while index < len(tokens):
        token = tokens[index]
        if token.startswith("..."):
            braces.append(False)
        elif token == "{":
            braces.append(True)
            depth += 1
        elif token == "}":
            depth -= braces.pop()
        elif token == "(":
            while tokens[index] != ")":
                index += 1
        elif token != ")" and depth == 0:
            fields.add(token)
        index += 1
    return fields


def expected_fields(selection: str) -> set[str]:
    fields = top_fields(selection)
    return fields | {PYCTI_ID_FIELDS[f] for f in fields if f in PYCTI_ID_FIELDS} | {"createdById"}


def descriptor(slug: str) -> dict:
    return json.loads((ROOT / f"action_opencti_{slug}.json").read_text())


def test_top_fields_parser():
    assert top_fields("id a { b c } d(first: 1) { e } ... on X { f g { h } }") == {"id", "a", "d", "f", "g"}


@pytest.mark.parametrize(("slug", "selection"), ACTIONS.items())
def test_results_declare_the_attribute_set(slug, selection):
    results = descriptor(slug)["results"]
    if slug.startswith("get_"):
        assert results["required"] == ["found"]
        declared = set(results["properties"]) - {"found", "matched_on"}
    else:
        assert set(results["properties"]) == set(results["required"]) == {"items", "total", "has_more", "next_cursor"}
        declared = set(results["properties"]["items"]["items"]["properties"])
    assert declared == expected_fields(selection)


def test_descriptors_are_registered():
    main = (ROOT / "main.py").read_text()
    for path in ROOT.glob("action_*.json"):
        data = json.loads(path.read_text())
        assert data["docker_parameters"] == f"opencti_{data['slug']}"
        assert f'"{data["docker_parameters"]}"' in main


def test_check_results_rejects_undeclared_fields_and_wrong_types():
    from tests.conftest import check_results

    check_results("get_observable_exact_match", {"found": False})
    with pytest.raises(AssertionError, match="not_a_field"):
        check_results("get_observable_exact_match", {"found": True, "not_a_field": 1})
    with pytest.raises(Exception, match="is not of type"):
        check_results(
            "list_indicators",
            {"items": [{"x_opencti_score": "high"}], "total": 1, "has_more": False, "next_cursor": None},
        )
