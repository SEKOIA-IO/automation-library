from typing import Any

from opencti_modules.attributes import INDICATOR_ATTRIBUTES
from opencti_modules.base import OpenCTIAction
from opencti_modules.errors import ArgumentError
from opencti_modules.filters import (
    eq_filter,
    get_bool,
    get_datetime,
    get_enum,
    get_limit,
    get_string,
    get_string_list,
    validate_user_filters,
)

ORDER_BY = (
    "created_at",
    "updated_at",
    "created",
    "modified",
    "valid_from",
    "valid_until",
    "x_opencti_score",
    "name",
    "_score",
)
ORDER_MODES = ("asc", "desc")


def get_min_score(arguments: dict[str, Any]) -> int | None:
    value = arguments.get("min_score")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float) or int(value) != value or not 0 <= value <= 100:
        raise ArgumentError("min_score must be an integer between 0 and 100")
    return int(value)


class ListIndicators(OpenCTIAction):
    """List OpenCTI indicators, most recent first by default (example get_all_indicators_using_pagination.py)."""

    def run_action(self, arguments: dict[str, Any]) -> dict[str, Any]:
        search = get_string(arguments, "search")
        pattern_types = get_string_list(arguments, "pattern_types")
        main_observable_types = get_string_list(arguments, "main_observable_types")
        min_score = get_min_score(arguments)
        created_after = get_datetime(arguments, "created_after")
        include_revoked = get_bool(arguments, "include_revoked", False)
        user_filters = validate_user_filters(arguments.get("filters"))
        order_by = get_enum(arguments, "order_by", ORDER_BY, "created_at")
        order_mode = get_enum(arguments, "order_mode", ORDER_MODES, "desc")
        limit = get_limit(arguments)
        after = get_string(arguments, "after")

        filters: list[dict[str, Any]] = []
        if pattern_types:
            filters.append(eq_filter("pattern_type", pattern_types))
        if main_observable_types:
            filters.append(eq_filter("x_opencti_main_observable_type", main_observable_types))
        if min_score is not None:
            filters.append({"key": "x_opencti_score", "values": [str(min_score)], "operator": "gte"})
        if created_after:
            filters.append({"key": "created_at", "values": [created_after], "operator": "gte"})
        if not include_revoked:
            filters.append({"key": "revoked", "values": ["false"], "operator": "eq"})

        result = self.paginate(
            self.client.indicator.list,
            limit,
            after,
            filters=self.build_filter_group(filters, user_filters),
            search=search,
            orderBy=order_by,
            orderMode=order_mode,
            customAttributes=INDICATOR_ATTRIBUTES,
        )
        self.log(f"Retrieved {len(result['items'])} OpenCTI indicators", level="info")
        return result
