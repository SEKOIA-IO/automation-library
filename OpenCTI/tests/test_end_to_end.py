"""Smoke test against a real OpenCTI platform. Not run in CI: skipped unless the environment provides
OPENCTI_URL and OPENCTI_API_TOKEN (see the team vault entry "OpenCTI - automation tests").
Never commit URLs, tokens or object ids.

    OPENCTI_URL=... OPENCTI_API_TOKEN=... uv run pytest tests/test_end_to_end.py --no-cov -s
"""

import os
from unittest.mock import Mock

import pytest

from opencti_modules import OpenCTIModule
from opencti_modules.account_validator import OpenCTIAccountValidator
from opencti_modules.action_get_attack_pattern import GetAttackPatternByMitreId
from opencti_modules.action_get_entity import GetEntityByNameOrAlias
from opencti_modules.action_list_indicators import ListIndicators
from opencti_modules.action_list_marking_definitions import ListMarkingDefinitions
from opencti_modules.action_list_reports import ListReports
from opencti_modules.action_observables import GetObservableExactMatch, SearchObservables

URL = os.environ.get("OPENCTI_URL")
TOKEN = os.environ.get("OPENCTI_API_TOKEN")

pytestmark = pytest.mark.skipif(not (URL and TOKEN), reason="OPENCTI_URL / OPENCTI_API_TOKEN not set")


@pytest.fixture
def module():
    module = OpenCTIModule()
    module.configuration = {
        "base_url": URL,
        "api_token": TOKEN,
        "verify_certificate": os.environ.get("OPENCTI_VERIFY_CERTIFICATE", "true").lower() != "false",
    }
    return module


def run(module, symphony_storage, action_class, arguments):
    action = action_class(module=module, data_path=symphony_storage)
    action.log = Mock()
    action.error = Mock()
    result = action.run(arguments)
    assert not action.error.called, action.error.call_args
    return result


def test_account_validator(module, symphony_storage):
    validator = OpenCTIAccountValidator(module=module, data_path=symphony_storage)
    validator.error = Mock()
    assert validator.validate() is True


def test_list_actions(module, symphony_storage):
    for action_class, arguments in [
        (ListIndicators, {"limit": 5}),
        (ListReports, {"limit": 5}),
        (ListMarkingDefinitions, {}),
        (SearchObservables, {"search": os.environ.get("OPENCTI_SEARCH", "example"), "limit": 5}),
    ]:
        result = run(module, symphony_storage, action_class, arguments)
        assert set(result) == {"items", "total", "has_more", "next_cursor"}
        print(action_class.__name__, result["total"], len(result["items"]))


def test_list_indicators_next_page(module, symphony_storage):
    first = run(module, symphony_storage, ListIndicators, {"limit": 2})
    if first["next_cursor"]:
        second = run(module, symphony_storage, ListIndicators, {"limit": 2, "after": first["next_cursor"]})
        assert {i["id"] for i in first["items"]}.isdisjoint({i["id"] for i in second["items"]})


def test_get_actions(module, symphony_storage):
    for action_class, arguments in [
        (GetAttackPatternByMitreId, {"mitre_id": "T1059.001"}),
        (GetEntityByNameOrAlias, {"name": os.environ.get("OPENCTI_ENTITY_NAME", "APT28")}),
        (GetObservableExactMatch, {"value": os.environ.get("OPENCTI_OBSERVABLE", "8.8.8.8")}),
    ]:
        result = run(module, symphony_storage, action_class, arguments)
        assert isinstance(result["found"], bool)
        print(action_class.__name__, result["found"], result.get("matched_on"))
