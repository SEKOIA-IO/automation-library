import json
import sys
from collections.abc import Callable
from pathlib import Path
from shutil import rmtree
from tempfile import mkdtemp
from typing import Any
from unittest.mock import Mock

import jsonschema
import pytest
import requests_mock as requests_mock_module
from sekoia_automation import constants

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from opencti_modules import OpenCTIModule  # noqa: E402

BASE_URL = "https://opencti.example.com"
GRAPHQL_URL = f"{BASE_URL}/graphql"
TOKEN = "fake-token"


@pytest.fixture
def symphony_storage():
    original_storage = constants.DATA_STORAGE
    constants.DATA_STORAGE = mkdtemp()

    yield Path(constants.DATA_STORAGE)

    rmtree(constants.DATA_STORAGE)
    constants.DATA_STORAGE = original_storage


DESCRIPTOR_SLUGS = {
    "ListIndicators": "list_indicators",
    "ListReports": "list_reports",
    "GetAttackPatternByMitreId": "get_attack_pattern_by_mitre_id",
    "GetEntityByNameOrAlias": "get_entity_by_name_or_alias",
    "ListMarkingDefinitions": "list_marking_definitions",
    "GetObservableExactMatch": "get_observable_exact_match",
    "SearchObservables": "search_observables",
}


def check_results(slug: str, results: dict) -> None:
    """Results must validate against the descriptor and only contain declared fields."""
    schema = json.loads((ROOT_DIR / f"action_opencti_{slug}.json").read_text())["results"]
    jsonschema.validate(results, schema)
    if slug.startswith("get_"):
        rows, declared = [results], set(schema["properties"])
    else:
        rows, declared = results["items"], set(schema["properties"]["items"]["items"]["properties"])
    undeclared = {key for row in rows for key in row} - declared
    assert not undeclared, f"{slug}: fields not declared in the descriptor: {sorted(undeclared)}"


@pytest.fixture
def make_action(symphony_storage) -> Callable[..., Any]:
    def factory(action_class, **configuration):
        module = OpenCTIModule()
        module.configuration = {"base_url": BASE_URL, "api_token": TOKEN, **configuration}
        action = action_class(module=module, data_path=symphony_storage)
        action.log = Mock()
        action.error = Mock()

        slug = DESCRIPTOR_SLUGS.get(action_class.__name__)
        if slug is not None:
            run = action.run

            def checked_run(arguments):
                results = run(arguments)
                if results is not None:
                    check_results(slug, results)
                return results

            action.run = checked_run
        return action

    return factory


@pytest.fixture
def requests_mock():
    with requests_mock_module.Mocker() as mocker:
        yield mocker


def connection(root: str, nodes: list[dict], has_next: bool = False, end_cursor: str | None = "cursor-1", total=None):
    """GraphQL body of a pycti list query."""
    return {
        "data": {
            root: {
                "edges": [{"node": node} for node in nodes],
                "pageInfo": {
                    "startCursor": "cursor-0",
                    "endCursor": end_cursor,
                    "hasNextPage": has_next,
                    "hasPreviousPage": False,
                    "globalCount": len(nodes) if total is None else total,
                },
            }
        }
    }


def allowed_markings(ids: list[str]) -> dict:
    """GraphQL body of the `me { allowed_marking }` query."""
    return {"data": {"me": {"allowed_marking": [{"id": marking_id} for marking_id in ids]}}}


def is_allowed_markings_query(request) -> bool:
    return "allowed_marking" in request.json()["query"]


def graphql_error(name: str, message: str, http_status: int = 200) -> dict:
    return {
        "errors": [
            {
                "message": message,
                "name": name,
                "extensions": {"code": name, "data": {"http_status": http_status, "genre": "TECHNICAL"}},
            }
        ],
        "data": None,
    }


INCOMPATIBLE_BODY = {
    "errors": [
        {
            "message": 'Unknown argument "toStix" on field "Query.indicators".',
            "extensions": {"code": "GRAPHQL_VALIDATION_FAILED"},
        }
    ]
}


def meta(node: dict) -> dict:
    """Add the COMMON_META fields as the API returns them."""
    return {
        **node,
        "createdBy": {"id": "author-1", "name": "Example CERT", "entity_type": "Organization"},
        "objectMarking": [{"id": "marking-1", "definition_type": "TLP", "definition": "TLP:AMBER"}],
        "objectLabel": [{"id": "label-1", "value": "c2"}],
    }


def external_references(*references: dict) -> dict:
    return {"edges": [{"node": reference} for reference in references]}
