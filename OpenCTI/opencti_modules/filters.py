from datetime import datetime
from typing import Any

from opencti_modules.errors import ArgumentError
from opencti_modules.pagination import DEFAULT_LIMIT, MAX_LIMIT

INVALID_FILTERS_MESSAGE = "Invalid filters: expected an OpenCTI FilterGroup {mode, filters, filterGroups}"
FILTER_MODES = {"and", "or"}
FILTER_FIELDS = {"key", "values", "operator", "mode"}
GROUP_FIELDS = {"mode", "filters", "filterGroups"}
# Levels of nested filterGroups below the root group: deeper is not a real use case and would exhaust the recursion
MAX_NESTED_GROUPS = 10


def validate_user_filters(filters: Any) -> dict[str, Any] | None:
    """Check the shape of the advanced `filters` argument, nested groups included.

    Only the structure is checked: filter keys, operators and values are validated by the platform.
    Unknown fields are rejected here: the platform would answer "Field ... is not defined by type", which reads as an
    incompatible server. `{}` (an untouched object argument) means no filter, like None.
    """
    if filters is None or filters == {}:
        return None
    if not _is_filter_group(filters, depth=0):
        raise ArgumentError(INVALID_FILTERS_MESSAGE)
    return filters


def _is_mode(value: Any) -> bool:
    # isinstance first: a list or a dict mode is not hashable
    return isinstance(value, str) and value in FILTER_MODES


def _is_filter_group(group: Any, depth: int) -> bool:
    """FilterGroup {mode: FilterMode!, filters: [Filter!]!, filterGroups: [FilterGroup!]!}."""
    return (
        depth <= MAX_NESTED_GROUPS
        and isinstance(group, dict)
        and set(group) <= GROUP_FIELDS
        and _is_mode(group.get("mode"))
        and isinstance(group.get("filters"), list)
        and isinstance(group.get("filterGroups"), list)
        and all(_is_filter(entry) for entry in group["filters"])
        and all(_is_filter_group(nested, depth + 1) for nested in group["filterGroups"])
    )


def _is_filter(entry: Any) -> bool:
    """Filter {key: [String!]! (a string is accepted), values: [Any!]!, operator: FilterOperator, mode: FilterMode}."""
    if not isinstance(entry, dict) or not set(entry) <= FILTER_FIELDS:
        return False
    key = entry.get("key")
    keys = key if isinstance(key, list) else [key]
    operator = entry.get("operator")
    mode = entry.get("mode")
    return (
        bool(keys)
        and all(isinstance(k, str) and k.strip() for k in keys)
        and isinstance(entry.get("values"), list)
        and (operator is None or (isinstance(operator, str) and bool(operator.strip())))
        and (mode is None or _is_mode(mode))
    )


def build_filter_group(filters: list[dict[str, Any]], user_filters: dict[str, Any] | None) -> dict[str, Any] | None:
    """AND group of the filters built from the arguments, with the user FilterGroup as a nested group."""
    if not filters and not user_filters:
        return None
    return {"mode": "and", "filters": list(filters), "filterGroups": [user_filters] if user_filters else []}


def eq_filter(key: str, values: list[Any]) -> dict[str, Any]:
    return {"key": key, "values": values, "operator": "eq", "mode": "or"}


def get_limit(arguments: dict[str, Any], default: int = DEFAULT_LIMIT) -> int:
    limit = arguments.get("limit")
    if limit is None:
        return default
    if isinstance(limit, bool) or not isinstance(limit, int | float) or int(limit) != limit:
        raise ArgumentError(f"limit must be between 1 and {MAX_LIMIT}")
    if not 1 <= int(limit) <= MAX_LIMIT:
        raise ArgumentError(f"limit must be between 1 and {MAX_LIMIT}")
    return int(limit)


def get_string(arguments: dict[str, Any], name: str, required: bool = False) -> str | None:
    value = arguments.get(name)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise ArgumentError(f"{name} is required")
        return None
    if not isinstance(value, str):
        raise ArgumentError(f"{name} must be a string")
    return value.strip()


def get_string_list(arguments: dict[str, Any], name: str) -> list[str] | None:
    value = arguments.get(name)
    if value is None or value == []:
        return None
    if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
        raise ArgumentError(f"{name} must be a list of non-empty strings")
    return [item.strip() for item in value]


def get_enum(arguments: dict[str, Any], name: str, allowed: tuple[str, ...], default: str) -> str:
    value = arguments.get(name)
    if value is None or value == "":
        return default
    if value not in allowed:
        raise ArgumentError(f"{name} must be one of {', '.join(allowed)}")
    return str(value)


def get_bool(arguments: dict[str, Any], name: str, default: bool) -> bool:
    value = arguments.get(name)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ArgumentError(f"{name} must be a boolean")
    return value


def get_datetime(arguments: dict[str, Any], name: str) -> str | None:
    value = get_string(arguments, name)
    if value is None:
        return None
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ArgumentError(f"{name} must be an ISO 8601 date-time") from None
    return value
