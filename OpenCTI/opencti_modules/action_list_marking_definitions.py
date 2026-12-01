from typing import Any

from opencti_modules.attributes import MARKING_ATTRIBUTES
from opencti_modules.base import OpenCTIAction
from opencti_modules.filters import eq_filter, get_limit, get_string_list

DEFAULT_MARKING_LIMIT = 500


class ListMarkingDefinitions(OpenCTIAction):
    """List the marking definitions (get_marking_definitions.py).

    The platform returns every definition, whatever markings the user is allowed to see (checked on 7.261124).

    pycti `MarkingDefinition.list` has no `search` and no `getAll` parameter.
    """

    def run_action(self, arguments: dict[str, Any]) -> dict[str, Any]:
        definition_types = get_string_list(arguments, "definition_types")
        limit = get_limit(arguments, default=DEFAULT_MARKING_LIMIT)

        filters = [eq_filter("definition_type", definition_types)] if definition_types else []
        result = self.paginate(
            self.client.marking_definition.list,
            limit,
            None,
            filters=self.build_filter_group(filters, None),
            orderBy="definition_type",
            orderMode="asc",
            customAttributes=MARKING_ATTRIBUTES,
        )
        self.log(f"Retrieved {len(result['items'])} OpenCTI marking definitions", level="info")
        return result
