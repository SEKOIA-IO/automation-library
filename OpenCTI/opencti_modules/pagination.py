from collections.abc import Callable
from typing import Any

PAGE_SIZE = 500  # platform ES_DEFAULT_PAGINATION
DEFAULT_LIMIT = 100
MAX_LIMIT = 1000


def paginate(list_method: Callable[..., Any], limit: int, after: str | None, **kwargs: Any) -> dict[str, Any]:
    """Call a pycti `list` method with `withPagination=True` until `limit` items or the last page.

    `getAll` is never used: it is unbounded. Ordering is delegated to the server.
    """
    entities: list[dict[str, Any]] = []
    cursor = after
    has_next = True
    total: int | None = None
    while has_next and len(entities) < limit:
        page = list_method(first=min(PAGE_SIZE, limit - len(entities)), after=cursor, withPagination=True, **kwargs)
        page_entities = page.get("entities") or []
        entities += page_entities
        info = page.get("pagination") or {}
        total = info.get("globalCount", total)
        cursor = info.get("endCursor")
        has_next = bool(info.get("hasNextPage")) and cursor is not None
        if not page_entities:
            # Guard against a server announcing more pages without returning rows
            has_next = False
    return {"items": entities, "total": total, "has_more": has_next, "next_cursor": cursor if has_next else None}
