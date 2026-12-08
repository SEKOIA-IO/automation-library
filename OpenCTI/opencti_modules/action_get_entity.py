from typing import Any

from opencti_modules.attributes import SDO_ATTRIBUTES
from opencti_modules.base import OpenCTIAction
from opencti_modules.filters import get_string, get_string_list


class GetEntityByNameOrAlias(OpenCTIAction):
    """Get the STIX domain object whose name or alias equals the input (get_entity_by_name_or_alias.py).

    1. `get_by_stix_id_or_name(name, fieldName="aliases")`: name, then `aliases` (2 requests in pycti).
    2. `read(filters={x_opencti_aliases})`: identities, locations, courses of action and vulnerabilities store
       their aliases in `x_opencti_aliases`.

    `types` takes any Stix-Domain-Object type, validated by the platform like the API (default: all of them).
    As pycti `read()`, the first match is returned when several objects match: restrict `types` to choose.
    """

    def run_action(self, arguments: dict[str, Any]) -> dict[str, Any]:
        name = get_string(arguments, "name", required=True) or ""
        types = get_string_list(arguments, "types")

        entity = self.client.stix_domain_object.get_by_stix_id_or_name(
            name=name, types=types, fieldName="aliases", customAttributes=SDO_ATTRIBUTES
        )
        if entity is not None:
            # representative.main is the name of every named type (and is selected for all of them)
            representative = (entity.get("representative") or {}).get("main") or entity.get("name") or ""
            matched_on = "name" if str(representative).casefold() == name.casefold() else "aliases"
        else:
            entity = self.client.stix_domain_object.read(
                types=types,
                filters={
                    "mode": "and",
                    "filters": [{"key": "x_opencti_aliases", "values": [name]}],
                    "filterGroups": [],
                },
                customAttributes=SDO_ATTRIBUTES,
            )
            matched_on = "x_opencti_aliases"

        if entity is None:
            self.log(f"No OpenCTI entity found for {name}", level="info")
            return {"found": False}

        self.log(f"Found OpenCTI entity for {name} (matched on {matched_on})", level="info")
        return {"found": True, "matched_on": matched_on, **entity}
