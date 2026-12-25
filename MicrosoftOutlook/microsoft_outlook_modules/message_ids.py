"""Build exact Graph matches while accepting normalized SIEM identifiers."""

from .errors import ActionInputError
from .graph import odata_escape


def message_id_forms(value: str) -> tuple[str, ...]:
    value = value.strip()
    if not value or any(c in value for c in "\r\n"):
        raise ActionInputError("Use a non-empty, single-line Internet Message-ID.", field="email_message_id")
    inner = value[1:-1] if value.startswith("<") and value.endswith(">") else value
    if not inner or "<" in inner or ">" in inner:
        return (value,)
    return f"<{inner}>", inner


def message_id_filter(value: str) -> str:
    clauses = [f"internetMessageId eq '{odata_escape(form)}'" for form in message_id_forms(value)]
    return "(" + " or ".join(clauses) + ")"
