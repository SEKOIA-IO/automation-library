from typing import Any

from opencti_modules.attributes import ALLOWED_MARKING_ATTRIBUTES, MARKING_ATTRIBUTES
from opencti_modules.base import OpenCTIAction
from opencti_modules.filters import eq_filter, get_limit, get_string, get_string_list

DEFAULT_MARKING_LIMIT = 500


class ListMarkingDefinitions(OpenCTIAction):
    """List the marking definitions the configured user is allowed to see (get_marking_definitions.py).

    The platform returns every definition, whatever markings the user is allowed to see (checked on 7.261124),
    so the listing is restricted to the ids of the user's `allowed_marking` (pycti `User.me`, one extra request).
    No allowed marking: empty result.

    pycti `MarkingDefinition.list` has no `search` and no `getAll` parameter.
    `after` resumes from a previous `next_cursor` (added on top of the spec, which had none).
    """

    def run_action(self, arguments: dict[str, Any]) -> dict[str, Any]:
        definition_types = get_string_list(arguments, "definition_types")
        limit = get_limit(arguments, default=DEFAULT_MARKING_LIMIT)
        after = get_string(arguments, "after")

        allowed_ids = self.allowed_marking_ids()
        if not allowed_ids:
            # An empty "id" filter would match everything: never send it
            self.log("The OpenCTI user has no allowed marking definition", level="info")
            return {"items": [], "total": 0, "has_more": False, "next_cursor": None}

        filters = [eq_filter("id", allowed_ids)]
        if definition_types:
            filters.append(eq_filter("definition_type", definition_types))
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

    def allowed_marking_ids(self) -> list[str]:
        """Ids of the markings the configured user may see. Anything unexpected counts as none (fail closed)."""
        try:
            me = self.client.user.me(customAttributes=ALLOWED_MARKING_ATTRIBUTES)
        except TypeError, KeyError, AttributeError:
            # pycti indexes result["data"]["me"] without checks: a malformed answer must not list everything
            self.log("Unexpected answer from OpenCTI when reading the allowed markings of the user", level="warning")
            return []
        markings = (me or {}).get("allowed_marking") or []
        return [marking["id"] for marking in markings if isinstance(marking, dict) and marking.get("id")]
