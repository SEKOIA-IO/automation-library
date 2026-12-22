from typing import Any

from opencti_modules.attributes import REPORT_ATTRIBUTES
from opencti_modules.base import OpenCTIAction
from opencti_modules.filters import (
    eq_filter,
    get_datetime,
    get_enum,
    get_limit,
    get_string,
    get_string_list,
    validate_user_filters,
)

ORDER_BY = ("published", "created_at", "updated_at", "created", "modified", "name", "_score")
ORDER_MODES = ("asc", "desc")


class ListReports(OpenCTIAction):
    """List OpenCTI reports, most recently published first by default (get_all_reports_using_pagination.py)."""

    def run_action(self, arguments: dict[str, Any]) -> dict[str, Any]:
        search = get_string(arguments, "search")
        report_types = get_string_list(arguments, "report_types")
        published_after = get_datetime(arguments, "published_after")
        published_before = get_datetime(arguments, "published_before")
        user_filters = validate_user_filters(arguments.get("filters"))
        order_by = get_enum(arguments, "order_by", ORDER_BY, "published")
        order_mode = get_enum(arguments, "order_mode", ORDER_MODES, "desc")
        limit = get_limit(arguments)
        after = get_string(arguments, "after")

        filters: list[dict[str, Any]] = []
        if report_types:
            filters.append(eq_filter("report_types", report_types))
        if published_after:
            filters.append({"key": "published", "values": [published_after], "operator": "gte"})
        if published_before:
            filters.append({"key": "published", "values": [published_before], "operator": "lte"})

        result = self.paginate(
            self.client.report.list,
            limit,
            after,
            filters=self.build_filter_group(filters, user_filters),
            search=search,
            orderBy=order_by,
            orderMode=order_mode,
            # Never the pycti default field set: it embeds every object of the report
            customAttributes=REPORT_ATTRIBUTES,
        )
        self.log(f"Retrieved {len(result['items'])} OpenCTI reports", level="info")
        return result
