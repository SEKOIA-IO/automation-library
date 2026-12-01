from datetime import datetime
from typing import Any

from opencti_modules.errors import ArgumentError
from opencti_modules.pagination import DEFAULT_LIMIT, MAX_LIMIT

INVALID_FILTERS_MESSAGE = "Invalid filters: expected an OpenCTI FilterGroup {mode, filters, filterGroups}"
FILTER_MODES = {"and", "or"}


def validate_user_filters(filters: Any) -> dict[str, Any] | None:
    """Check the shape of the advanced `filters` argument. Keys are validated by the platform."""
    if filters is None:
        return None
    if (
        not isinstance(filters, dict)
        or filters.get("mode") not in FILTER_MODES
        or not isinstance(filters.get("filters"), list)
        or not isinstance(filters.get("filterGroups"), list)
    ):
        raise ArgumentError(INVALID_FILTERS_MESSAGE)
    return filters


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


def get_string_list(arguments: dict[str, Any], name: str, allowed: set[str] | None = None) -> list[str] | None:
    value = arguments.get(name)
    if value is None or value == []:
        return None
    if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
        raise ArgumentError(f"{name} must be a list of non-empty strings")
    values = [item.strip() for item in value]
    if allowed is not None:
        unknown = sorted(set(values) - allowed)
        if unknown:
            raise ArgumentError(f"{name}: unsupported value(s) {', '.join(unknown)}")
    return values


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
