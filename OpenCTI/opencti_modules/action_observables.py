import re
from typing import Any

from opencti_modules.attributes import SCO_ATTRIBUTES
from opencti_modules.base import OpenCTIAction
from opencti_modules.filters import (
    eq_filter,
    get_enum,
    get_limit,
    get_string,
    get_string_list,
    validate_user_filters,
)

MATCH_KEYS = ("auto", "value", "name", "hashes.MD5", "hashes.SHA-1", "hashes.SHA-256", "hashes.SHA-512")
HEX_PATTERN = re.compile(r"^[0-9a-fA-F]+$")
HASH_KEYS_BY_LENGTH = {32: "hashes.MD5", 40: "hashes.SHA-1", 64: "hashes.SHA-256", 128: "hashes.SHA-512"}


def detect_match_key(value: str) -> str:
    """Filter key for `auto`: hex strings of a hash length match the hash, anything else the observable value."""
    if HEX_PATTERN.match(value):
        return HASH_KEYS_BY_LENGTH.get(len(value), "value")
    return "value"


class GetObservableExactMatch(OpenCTIAction):
    """Get the single observable whose value / file name / hash equals the input (get_observable_exact_match.py)."""

    def run_action(self, arguments: dict[str, Any]) -> dict[str, Any]:
        value = get_string(arguments, "value", required=True) or ""
        match_key = get_enum(arguments, "match_key", MATCH_KEYS, "auto")
        observable_types = get_string_list(arguments, "observable_types")

        key = detect_match_key(value) if match_key == "auto" else match_key
        filters: list[dict[str, Any]] = [{"key": key, "values": [value]}]
        if observable_types:
            # read() has no `types` parameter
            filters.append(eq_filter("entity_type", observable_types))

        observable = self.client.stix_cyber_observable.read(
            filters=self.build_filter_group(filters, None), customAttributes=SCO_ATTRIBUTES
        )
        if observable is None:
            self.log(f"No OpenCTI observable found for {key} = {value}", level="info")
            return {"found": False}

        self.log(f"Found OpenCTI observable for {key} = {value}", level="info")
        return {"found": True, **observable}


class SearchObservables(OpenCTIAction):
    """Full-text search of observables, best matches first (get_observables_search.py)."""

    def run_action(self, arguments: dict[str, Any]) -> dict[str, Any]:
        search = get_string(arguments, "search", required=True)
        observable_types = get_string_list(arguments, "observable_types")
        user_filters = validate_user_filters(arguments.get("filters"))
        limit = get_limit(arguments)
        after = get_string(arguments, "after")

        result = self.paginate(
            self.client.stix_cyber_observable.list,
            limit,
            after,
            types=observable_types,
            filters=self.build_filter_group([], user_filters),
            search=search,
            orderBy="_score",
            orderMode="desc",
            customAttributes=SCO_ATTRIBUTES,
        )
        self.log(f"Retrieved {len(result['items'])} OpenCTI observables", level="info")
        return result
