import re
from typing import Any

from opencti_modules.attributes import ATTACK_PATTERN_ATTRIBUTES
from opencti_modules.base import OpenCTIAction
from opencti_modules.errors import ArgumentError
from opencti_modules.filters import get_bool, get_string

MITRE_ID_PATTERN = re.compile(r"^T\d{4}(\.\d{3})?$")


class GetAttackPatternByMitreId(OpenCTIAction):
    """Get the OpenCTI attack pattern of a MITRE ATT&CK technique ID (get_attack_pattern_by_mitre_id.py).

    `attack_pattern.read(filters=...)` is not used: in pycti 7.261026.0 it does not forward `customAttributes`
    (it fetches up to 500 rows with the full default field set). `list(first=1)` is what `read()` does internally.
    """

    def run_action(self, arguments: dict[str, Any]) -> dict[str, Any]:
        mitre_id = (get_string(arguments, "mitre_id", required=True) or "").upper()
        if not MITRE_ID_PATTERN.match(mitre_id):
            raise ArgumentError(f"Invalid MITRE technique ID: {mitre_id} (expected e.g. T1059 or T1059.001)")
        include_revoked = get_bool(arguments, "include_revoked", False)

        filters: list[dict[str, Any]] = [{"key": "x_mitre_id", "values": [mitre_id]}]
        if not include_revoked:
            filters.append({"key": "revoked", "values": ["false"]})

        results = self.client.attack_pattern.list(
            filters=self.build_filter_group(filters, None),
            first=1,
            orderBy="modified",
            orderMode="desc",
            customAttributes=ATTACK_PATTERN_ATTRIBUTES,
        )
        if not results:
            self.log(f"No OpenCTI attack pattern found for {mitre_id}", level="info")
            return {"found": False}

        self.log(f"Found OpenCTI attack pattern for {mitre_id}", level="info")
        return {"found": True, **results[0]}
