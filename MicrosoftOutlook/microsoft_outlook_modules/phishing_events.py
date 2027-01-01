"""Versioned evidence events: one reported original per event, linked to its report."""

import hashlib
import json
from copy import deepcopy
from datetime import datetime
from email.utils import getaddresses, parsedate_to_datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit

from sekoia_automation.constants import EVENT_BYTES_MAX_SIZE


def _addresses(value: str) -> list[str]:
    try:
        return list(dict.fromkeys(address for _, address in getaddresses([value]) if "@" in address))
    except RecursionError, ValueError, IndexError:
        return []


def _destinations(urls: list[str]) -> list[str]:
    """Decode recognized Microsoft Safe Links without following any remote URL."""
    result = []
    seen: set[str] = set()
    for url in urls:
        try:
            parsed = urlsplit(url)
            host = (parsed.hostname or "").lower()
            if host.endswith(".safelinks.protection.outlook.com"):
                candidate = parse_qs(parsed.query).get("url", [url])[0]
                target = urlsplit(candidate)
                if target.scheme.lower() in {"http", "https"} and target.hostname:
                    url = candidate
        except ValueError:
            continue
        if url not in seen:
            seen.add(url)
            result.append(url)
    return result


def _prepare_original(original: dict[str, Any]) -> dict[str, Any]:
    result = deepcopy(original)
    for field in ("from", "to", "cc", "reply_to"):
        key = f"{field}_addresses"
        if key not in result:
            result[key] = _addresses(str(result.get(field) or ""))
    result.setdefault("sender_addresses", _addresses(", ".join(result.get("headers_map", {}).get("sender", []))))
    date = str(result.get("date") or "")
    if date:
        try:
            try:
                parsed_date = datetime.fromisoformat(date)
            except ValueError:
                parsed_date = parsedate_to_datetime(date)
            if parsed_date.tzinfo is not None:
                result["origination_timestamp"] = parsed_date.isoformat()
        except ValueError:
            pass  # Keep the original date, without inventing a timezone or timestamp.
        except TypeError:
            pass
        except OverflowError:
            pass
    result["destination_urls"] = _destinations(result.get("urls") or [])
    # Keep the native list structure: filenames and addresses must never be interpolated into JSON.
    result["attachment_files"] = []
    for attachment in result.get("nested_attachments") or []:
        file = {
            target: attachment[source]
            for source, target in (("name", "name"), ("content_type", "mime_type"), ("size", "size"))
            if attachment.get(source) is not None
        }
        if attachment.get("sha256"):
            file["hash"] = {"sha256": attachment["sha256"]}
        result["attachment_files"].append({"file": file})
    return result


def failed_report_event(scope: str, user: str, identifier: str, received: str) -> str:
    """Emit a stable, minimal event even if normalization of the original failed."""
    identity = [scope, user, identifier, None, None]
    return json.dumps(
        {
            "id": identifier,
            "collection_mailbox": user,
            "received_datetime": received,
            "schema_version": 2,
            "event_type": "microsoft_graph_mail_phishing_report",
            "report_event_id": hashlib.sha256(json.dumps(identity).encode()).hexdigest(),
            "reported_email_count": 0,
            "eml_parsed_data": [],
            "extraction_status": "failed",
            "processing_errors": [{"code": "event_processing_failed", "message": "Could not normalize this report."}],
        }
    )


def _limit_urls(values: list[str]) -> list[str]:
    remaining = EVENT_BYTES_MAX_SIZE // 8
    kept = []
    for value in values:
        size = len(json.dumps(value)) + 2
        if size <= remaining:
            kept.append(value)
            remaining -= size
    return kept


def build_evidence_events(report: dict[str, Any], *, scope: str) -> list[str]:
    """Keep report IDs distinct from original Internet IDs and retry-stable event IDs.

    A report with no extracted originals still produces one explicit status event.
    All originals are delivered in the same acknowledged batch before checkpointing.
    """
    originals = report.get("eml_parsed_data") or []
    errors = report.get("processing_errors") or []
    # A failed sibling has no original of its own. Preserve the error on its
    # attachment metadata without marking unrelated originals as partial.
    if originals and errors and report.get("attachments"):
        parsed_ids = {item.get("source_attachment_id") for item in originals}
        attachments = [dict(item) for item in report["attachments"]]
        for item in attachments:
            identifier = item.get("attachment_id")
            if identifier and identifier not in parsed_ids:
                failures = [err for err in errors if err.get("attachment_id") == identifier]
                if failures:
                    item["processing_errors"] = failures
        report = report | {"attachments": attachments}
    events = []
    for index, original in enumerate(originals or [None]):
        event = {key: value for key, value in report.items() if key != "eml_parsed_data"}
        source_id = original.get("source_attachment_id") if original else None
        nested_errors = (
            []
            if original is None
            else [
                {
                    "code": "nested_attachment_unavailable",
                    "message": item["processing_error"],
                    "attachment_name": item.get("name", ""),
                    "attachment_id": source_id,
                }
                for item in original.get("nested_attachments", [])
                if item.get("processing_error")
            ]
        )
        event["processing_errors"] = [
            err for err in errors if not original or not err.get("attachment_id") or err["attachment_id"] == source_id
        ] + nested_errors
        status = "partial" if event["processing_errors"] else "complete"
        if original is None:
            status = "failed" if errors else "no_embedded_email"
        identity = [
            scope,
            report.get("collection_mailbox"),
            report["id"],
            source_id,
            index if original and not source_id else None,
        ]
        event.update(
            schema_version=2,
            report_event_id=hashlib.sha256(json.dumps(identity, ensure_ascii=True).encode()).hexdigest(),
            reported_email_count=len(originals),
            extraction_status=status,
            content_truncated=False,
            eml_parsed_data=[_prepare_original(original)] if original is not None else [],
        )
        if original is not None:
            event["reported_email_index"] = index
        encoded = json.dumps(event)
        if len(encoded.encode()) > EVENT_BYTES_MAX_SIZE:
            # Retain independently useful evidence before falling back to reference-only metadata.
            event.pop("body_content", None)
            event.pop("body_preview", None)
            event.pop("internet_message_headers", None)
            for parsed in event["eml_parsed_data"]:
                parsed.pop("body_html", None)
                parsed.pop("body_plain", None)
                parsed.pop("headers_map", None)
                # Retain ordered headers and the received_headers used by the companion intake.
            event["content_truncated"] = True
            if original is not None:
                event["extraction_status"] = "partial"
            event["processing_errors"].append(
                {
                    "code": "evidence_truncated",
                    "message": "Evidence exceeds intake size limit; retrieve source via Graph",
                }
            )
            encoded = json.dumps(event)
            if len(encoded.encode()) > EVENT_BYTES_MAX_SIZE:
                for parsed in event["eml_parsed_data"]:
                    parsed.pop("headers", None)
                encoded = json.dumps(event)
            if len(encoded.encode()) > EVENT_BYTES_MAX_SIZE:
                for parsed in event["eml_parsed_data"]:
                    for field in ("urls", "destination_urls"):
                        if field in parsed:
                            parsed[field] = _limit_urls(parsed[field])
                encoded = json.dumps(event)
            if len(encoded.encode()) > EVENT_BYTES_MAX_SIZE:
                keep = (
                    "event_type",
                    "schema_version",
                    "report_event_id",
                    "id",
                    "received_datetime",
                    "collection_mailbox",
                    "reported_email_count",
                    "reported_email_index",
                )
                event = {key: event[key] for key in keep if key in event}
                source = (
                    {}
                    if original is None
                    else {
                        key: original[key]
                        for key in (
                            "source_mail_id",
                            "source_attachment_id",
                            "source_sha256",
                            "source_graph_attachment_type",
                            "source_detected_format",
                        )
                        if key in original
                    }
                )
                event.update(
                    eml_parsed_data=[source] if source else [],
                    content_truncated=True,
                    extraction_status="partial" if original is not None else status,
                    processing_errors=[
                        {
                            "code": "evidence_truncated",
                            "message": "Evidence exceeds intake size limit; retrieve source via Graph",
                        }
                    ],
                )
                encoded = json.dumps(event)
        events.append(encoded)
    return events
