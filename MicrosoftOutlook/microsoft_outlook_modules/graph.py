"""Bounded Graph mail operations shared by Outlook actions and connector."""

from collections.abc import Iterator
from typing import Any
from urllib.parse import quote, unquote, urlsplit

from requests import Session

from .errors import ActionInputError, AttachmentError, IncompleteResultsError

GRAPH_ROOT = "https://graph.microsoft.com/v1.0"
MAX_ATTACHMENT_SIZE = 4 * 1024 * 1024
REQUEST_TIMEOUT = (10, 30)


def graph_segment(value: str, *, safe: str = "") -> str:
    """Encode one raw or previously encoded Graph path segment exactly once."""
    try:
        return quote(unquote(value, errors="strict"), safe=safe)
    except UnicodeError as exc:
        raise ActionInputError("Expected a raw or UTF-8 URL-encoded identifier.", field="Graph identifier") from exc


def user_messages_url(user: str) -> str:
    return f"{GRAPH_ROOT}/users/{graph_segment(user, safe='@')}/messages"


def odata_escape(value: str) -> str:
    return value.replace("'", "''")


class MailGraph:
    def __init__(self, session: Session):
        self.session = session

    @staticmethod
    def user_path(user: str) -> str:
        return f"{GRAPH_ROOT}/users/{graph_segment(user)}"

    @staticmethod
    def check_url(url: str) -> None:
        parsed = urlsplit(url)
        if (parsed.scheme, parsed.netloc) != ("https", "graph.microsoft.com"):
            raise ValueError("Unexpected Graph pagination URL")
        if not parsed.path.startswith("/v1.0/") or parsed.fragment:
            raise ValueError("Unexpected Graph pagination path")

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        self.check_url(url)
        kwargs.setdefault("timeout", REQUEST_TIMEOUT)
        kwargs.setdefault("allow_redirects", False)
        response = self.session.request(method, url, **kwargs)
        response.raise_for_status()
        if 300 <= response.status_code < 400:
            response.close()
            raise ValueError("Unexpected redirect from Microsoft Graph")
        return response

    def json(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        response = self.request(method, url, **kwargs)
        return response.json() if response.content else {}

    def page(self, url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.json("GET", url, params=params)

    def collection(self, url: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for _ in range(50):
            payload = self.page(url, params)
            records.extend(payload.get("value", []))
            url = payload.get("@odata.nextLink", "")
            if not url:
                return records
            params = None
        raise IncompleteResultsError("Graph pagination limit reached; results are incomplete")

    def folder(self, user: str, folder: str) -> dict[str, Any]:
        # IDs and Graph well-known folder names are explicit, not inferred from length.
        # Display names can be resolved by list_folders; ambiguous names never select the first match.
        return self.json(
            "GET",
            f"{self.user_path(user)}/mailFolders/{graph_segment(folder)}",
            params={"$select": "id,displayName"},
        )

    def message_url(self, user: str, message_id: str) -> str:
        return f"{self.user_path(user)}/messages/{graph_segment(message_id)}"

    def attachments(self, user: str, message_id: str) -> list[dict[str, Any]]:
        return self.collection(
            f"{self.message_url(user, message_id)}/attachments",
            params={"$select": "id,name,contentType,size"},
        )

    def attachment_bytes(self, user: str, message_id: str, attachment: dict[str, Any]) -> bytes:
        return b"".join(self.attachment_chunks(user, message_id, attachment, MAX_ATTACHMENT_SIZE))

    def attachment_chunks(self, user: str, message_id: str, attachment: dict[str, Any], limit: int) -> Iterator[bytes]:
        """Bound both inline Graph content and streamed bytes, regardless of advertised size."""
        import base64

        error = (
            "Attachment exceeds the 4 MiB processing limit"
            if limit == MAX_ATTACHMENT_SIZE
            else "Attachment exceeds remaining download budget"
        )
        if (attachment.get("size") or 0) > limit:
            raise AttachmentError(error)
        content = attachment.get("contentBytes")
        if content is not None:
            if len(content) > ((limit + 2) // 3) * 4:
                raise AttachmentError(error)
            raw = base64.b64decode(content, validate=True)
            if len(raw) > limit:
                raise AttachmentError(error)
            yield raw
            return
        url = f"{self.message_url(user, message_id)}/attachments/{graph_segment(attachment['id'])}/$value"
        with self.request("GET", url, stream=True) as response:
            for chunk in response.iter_content(chunk_size=65536):
                limit -= len(chunk)
                if limit < 0:
                    raise AttachmentError(error)
                yield chunk
