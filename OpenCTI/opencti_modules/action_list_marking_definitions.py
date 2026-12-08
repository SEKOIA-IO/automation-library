from typing import Any

from opencti_modules.attributes import MARKING_ATTRIBUTES
from opencti_modules.base import OpenCTIAction
from opencti_modules.filters import eq_filter, get_limit, get_string, get_string_list

DEFAULT_MARKING_LIMIT = 500


class ListMarkingDefinitions(OpenCTIAction):
    """List the marking definitions (get_marking_definitions.py), as `marking_definition.list()` returns them.

    The platform returns every definition to any user with Access knowledge, whatever markings the user is allowed
    to see (checked on 7.261124): no extra restriction here, the action is on par with the API and the example.

    pycti `MarkingDefinition.list` has no `search` and no `getAll` parameter.
    `after` resumes from a previous `next_cursor` (added on top of the spec, which had none).
    """

    def run_action(self, arguments: dict[str, Any]) -> dict[str, Any]:
        definition_types = get_string_list(arguments, "definition_types")
        limit = get_limit(arguments, default=DEFAULT_MARKING_LIMIT)
        after = get_string(arguments, "after")

        filters = [eq_filter("definition_type", definition_types)] if definition_types else []
        result = self.paginate(
            self.client.marking_definition.list,
            limit,
            after,
            filters=self.build_filter_group(filters, None),
            orderBy="definition_type",
            orderMode="asc",
            customAttributes=MARKING_ATTRIBUTES,
        )
        self.log(f"Retrieved {len(result['items'])} OpenCTI marking definitions", level="info")
        return result
