"""Shared attachment download, evidence metadata and embedded-message parsing."""

import base64
import hashlib
from email.parser import BytesHeaderParser
from typing import Any
from uuid import uuid4

from s3path import S3Path

from .eml_parser import parse_eml_from_base64, parse_msg_from_base64
from .errors import AttachmentError, describe_error
from .graph import MAX_ATTACHMENT_SIZE, MailGraph

MAX_ATTACHMENT_ATTEMPTS = 3


def defer_collection(detail: dict[str, Any]) -> bool:
    """Mailbox-wide failures must never exhaust the per-message retry budget."""
    return bool(detail.get("authentication_endpoint")) or detail["code"] in {
        "rate_limited",
        "retry_delay_exceeded",
        "authentication_failed",
    }


def is_embedded_message(attachment: dict[str, Any]) -> bool:
    name = (attachment.get("name") or "").lower()
    content_type = (attachment.get("contentType") or "").lower()
    return (
        name.endswith((".eml", ".msg"))
        or content_type in {"message/rfc822", "application/vnd.ms-outlook"}
        or attachment.get("@odata.type") == "#microsoft.graph.itemAttachment"
    )


def detect_email_format(raw: bytes) -> str:
    """Identify the parsing route from downloaded bytes, never from the filename.

    The MSG signature identifies an OLE container; successful parsing is still required
    to establish that it contains a readable Outlook message.
    """
    if raw.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "msg"
    headers = BytesHeaderParser().parsebytes(raw)
    if any(headers.get(field) for field in ("From", "To", "Subject", "Date", "Message-ID")):
        return "eml"
    return "unknown"


def parse_embedded(raw: bytes, *, detected_format: str | None = None) -> dict[str, Any]:
    detected_format = detected_format or detect_email_format(raw)
    if detected_format == "unknown":
        raise AttachmentError("Attachment does not contain recognizable email headers")
    content = base64.b64encode(raw).decode("ascii")
    try:
        if detected_format == "msg":
            return parse_msg_from_base64(content)
        return parse_eml_from_base64(content)
    except AttachmentError:
        raise
    except Exception as exc:
        # Some extract-msg decoders raise bare Exception for corrupt streams.
        raise AttachmentError("Invalid or truncated embedded email") from exc


def collect_attachments(
    graph: MailGraph,
    user: str,
    message_id: str,
    *,
    data_path: Any = None,
    max_size_mb: int = 25,
    embedded_only: bool = False,
    collection_attempt: int | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    attachments = []
    parsed_emails = []
    errors = []
    remaining = max_size_mb * 1024 * 1024
    for item in graph.attachments(user, message_id):
        info = {
            "user": user,
            "message_id": message_id,
            "attachment_id": item["id"],
            "name": item.get("name") or "",
            "content_type": item.get("contentType") or "",
            "graph_attachment_type": item.get("@odata.type") or "",
            "size": item.get("size") or 0,
        }
        try:
            if info["graph_attachment_type"] == "#microsoft.graph.referenceAttachment":
                info["skipped"] = "reference_attachment"
                attachments.append(info)
                continue
            if data_path is not None:
                if not remaining or info["size"] > remaining:
                    raise AttachmentError("Attachment exceeds remaining download budget")
                name = f"outlook-{uuid4()}.bin"
                path = data_path / name
                digest = hashlib.sha256()
                prefix = bytearray()
                size = 0
                opened = False
                try:
                    with path.open("wb" if isinstance(path, S3Path) else "xb") as output:
                        opened = True
                        for chunk in graph.attachment_chunks(user, message_id, item, remaining):
                            remaining -= len(chunk)
                            size += len(chunk)
                            prefix.extend(chunk[: 65536 - len(prefix)])
                            digest.update(chunk)
                            output.write(chunk)
                except Exception:
                    if opened:
                        path.unlink(missing_ok=True)
                    raise
                info.update(
                    file_path=name,
                    size=size,
                    sha256=digest.hexdigest(),
                    detected_format=detect_email_format(bytes(prefix)),
                )
                attachments.append(info)
                continue
            explicit_email = is_embedded_message(item)
            probe_email = (item.get("contentType") or "").lower() in {"application/octet-stream", ""}
            if embedded_only and not explicit_email and info["size"] > MAX_ATTACHMENT_SIZE:
                info["skipped"] = "too_large"
                attachments.append(info)
                continue
            if embedded_only and not explicit_email and not probe_email:
                attachments.append(info)
                continue
            raw = graph.attachment_bytes(user, message_id, item)
            info.update(size=len(raw), sha256=hashlib.sha256(raw).hexdigest())
            info["detected_format"] = detect_email_format(raw)
            if explicit_email or info["detected_format"] != "unknown":
                parsed = parse_embedded(raw, detected_format=info["detected_format"])
                parsed.update(
                    source_mail_id=message_id,
                    source_attachment=item.get("name") or "",
                    source_attachment_id=item["id"],
                    source_sha256=info["sha256"],
                    source_graph_attachment_type=info["graph_attachment_type"],
                    source_detected_format=info["detected_format"],
                )
                parsed_emails.append(parsed)
                for warning in parsed.get("processing_errors", []):
                    errors.append(
                        {
                            "message_id": message_id,
                            "attachment_id": item["id"],
                            "retryable": False,
                            "outcome_unknown": False,
                            **warning,
                        }
                    )
        except Exception as exc:
            # Preserve the attachment reference and explicit failure, never silently claim complete analysis.
            detail = describe_error(exc)
            if collection_attempt is not None and (
                defer_collection(detail) or (detail["retryable"] and collection_attempt < MAX_ATTACHMENT_ATTEMPTS)
            ):
                # Do not checkpoint a report whose evidence can be recovered on a later poll.
                raise
            errors.append({"message_id": message_id, "attachment_id": item["id"], **detail})
        attachments.append(info)
    return attachments, parsed_emails, errors
