"""Utilities for parsing EML and MSG attachments."""

import base64
import codecs
import email
import email.policy
import hashlib
import io
import logging
import re
from datetime import datetime
from email.errors import InvalidBase64CharactersDefect, InvalidBase64LengthDefect, InvalidBase64PaddingDefect
from email.message import EmailMessage
from functools import cached_property
from html.parser import HTMLParser
from types import SimpleNamespace
from typing import Any, cast
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

_URL_RE = re.compile(r'https?://[^\s"<>\']+', re.IGNORECASE)


def _header_text(raw: str) -> str:
    """Recover bytes preserved by the email parser without leaking surrogates into JSON."""
    return raw.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def _header_addresses(header: Any) -> list[str]:
    return [_header_text(address.addr_spec) for address in getattr(header, "addresses", ()) if address.domain]


class BoundedEmailPolicy(email.policy.EmailPolicy):
    """Check raw folded fields before structured header decoding, including MIME parts."""

    def header_source_parse(self, sourcelines):
        size = sum(len(line.encode("utf-8", "surrogateescape")) for line in sourcelines)
        total = getattr(self, "_header_bytes", 0) + size
        if size > 16 * 1024 or total > 256 * 1024:
            # Never feed an oversized field to the structured parser, even when folded.
            # Reserve the remaining budget for the other headers and MIME boundaries.
            name = sourcelines[0].partition(":")[0]
            if not hasattr(self, "truncated"):
                object.__setattr__(self, "truncated", [])
            if len(self.truncated) < 8:
                sample = sourcelines[0].partition(":")[2].strip()
                for line in sourcelines[1:]:
                    if len(sample) >= 512:
                        break
                    sample = f"{sample} {line.strip()}".strip()
                self.truncated.append({"name": name[:128], "value": _header_text(sample)[:512]})
            return name[:128], ""

        object.__setattr__(self, "_header_bytes", total)
        return super().header_source_parse(sourcelines)


def _warning(message: str) -> dict[str, str]:
    return {"code": "body_decoding_warning", "message": message}


def _text_urls(text: str) -> list[str]:
    """Remove prose delimiters without stripping balanced URL brackets."""
    urls = []
    for url in _URL_RE.findall(text):
        excess = {
            closing: url.count(closing) - url.count(opening) for closing, opening in zip(")]}", "([{", strict=True)
        }
        end = len(url)
        while end:
            last = url[end - 1]
            if last in ".,;":
                end -= 1
            elif last in excess and excess[last] > 0:
                excess[last] -= 1
                end -= 1
            else:
                break
        urls.append(url[:end])
    return urls


class _HTMLURLs(HTMLParser):
    """Read link/resource attributes without treating markup as URL text."""

    URL_ATTRIBUTES = frozenset({"href", "src", "action", "formaction", "poster", "background", "cite", "originalsrc"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.urls: list[str] = []
        self._hidden_text_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self._hidden_text_depth += 1
        for name, value in attrs:
            if name in self.URL_ATTRIBUTES and value:
                # HTMLParser decodes attribute entities once; preserve encoded URL data.
                url = value.strip().replace("\r", "").replace("\n", "").replace("\t", "")
                self.urls.append(url.replace(" ", "%20"))

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self._hidden_text_depth:
            self._hidden_text_depth -= 1

    def handle_data(self, data):
        if not self._hidden_text_depth:
            self.urls.extend(_text_urls(data))


def _extract_urls(body_html: str, body_plain: str) -> list[str]:
    """Extract and deduplicate HTTP(S) URLs from HTML and plain text."""
    parser = _HTMLURLs()
    parser.feed(body_html)
    parser.close()
    seen: set[str] = set()
    urls: list[str] = []
    for url in [*parser.urls, *_text_urls(body_plain)]:
        try:
            parsed = urlsplit(url)
        except ValueError:
            continue
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            continue
        if url not in seen:
            seen.add(url)
            urls.append(url)
    return urls


def _extract_eml_parts(part: EmailMessage, result: dict[str, Any], bodies: dict[str, list[str]]) -> None:
    """Process attachments before bodies and do not descend into attached messages."""
    if (
        part.get_filename()
        or part.get_content_disposition() == "attachment"
        or part.get_content_type() == "message/rfc822"
        or (not part.is_multipart() and part.get_content_type() not in {"text/plain", "text/html"})
    ):
        if part.get_content_type() == "message/rfc822":
            result["nested_attachments"].append(
                {
                    "name": part.get_filename() or "",
                    "content_type": "message/rfc822",
                    "size": None,
                    "sha256": None,
                    "nested_email": True,
                }
            )
            return
        raw = part.get_payload(decode=True)
        invalid_base64 = any(
            isinstance(defect, InvalidBase64CharactersDefect | InvalidBase64LengthDefect | InvalidBase64PaddingDefect)
            for defect in part.defects
        )
        if raw is None or invalid_base64:
            # The email parser exposes attached messages as objects. Serializing them
            # can refold headers and normalize line endings: it is not original evidence.
            result["nested_attachments"].append(
                {
                    "name": part.get_filename() or "",
                    "content_type": part.get_content_type(),
                    "size": None,
                    "sha256": None,
                    "processing_error": (
                        "Attachment base64 data is invalid"
                        if invalid_base64
                        else "Attachment data is unavailable as original bytes"
                    ),
                }
            )
            return
        raw = raw if isinstance(raw, bytes) else b""
        result["nested_attachments"].append(
            {
                "name": part.get_filename() or "",
                "content_type": part.get_content_type(),
                "size": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
        )
        disposition = part.get_content_disposition()
        if part.get("Content-ID") or disposition:
            result["nested_attachments"][-1].update(
                content_id=str(part.get("Content-ID", "")),
                content_disposition=disposition or "",
                is_inline=disposition == "inline" or (disposition is None and bool(part.get("Content-ID"))),
            )
    elif part.is_multipart():
        for child in part.iter_parts():
            _extract_eml_parts(cast(EmailMessage, child), result, bodies)
    else:
        body_key = {"text/plain": "body_plain", "text/html": "body_html"}.get(part.get_content_type())
        if body_key:
            try:
                payload = part.get_content(errors="strict")
            except UnicodeError:
                payload = part.get_content(errors="replace")
                result.setdefault("processing_errors", []).append(
                    _warning("Email body charset decoding required replacement characters")
                )
            except LookupError:
                raw_body = cast(bytes, part.get_payload(decode=True) or b"")
                payload = raw_body.decode("utf-8", errors="replace")
                result.setdefault("processing_errors", []).append(
                    _warning("Email body charset is unknown; recovered text using UTF-8")
                )
            if isinstance(payload, str):
                bodies[body_key].append(payload)


def _header_evidence(message: email.message.Message) -> dict[str, Any]:
    """Preserve ordered, decoded header values and a case-insensitive multivalue lookup."""
    headers = []
    recovered: dict[str, Any] = {}
    warnings = []
    for (name, raw), (_, decoded) in zip(message.raw_items(), message.items(), strict=True):
        field = name.lower()
        value = str(decoded)
        if field in {"from", "to", "cc", "reply-to", "sender"} and getattr(decoded, "defects", False):
            value = _header_text(raw)
            addresses = _header_addresses(decoded)
            bracketed = re.findall(r"<([^<>\s@]+@[^<>\s@]+)>", value)
            if any(addr not in addresses for addr in bracketed):
                # The parser can mistake an address-like display name for the mailbox.
                # Keep independent bare recipients, but never promote that name to a sender.
                display_names = set(re.findall(r"([^<>,\s@]+@[^<>,\s@]+)\s*<", value))
                addresses = [addr for addr in addresses if addr not in display_names]
                addresses.extend(bracketed)
                warnings.append(
                    {"code": "malformed_address_header", "message": f"Malformed {field} header. Raw value retained."}
                )
            if addresses:
                recovered[field.replace("-", "_") + "_addresses"] = list(dict.fromkeys(addresses))
        headers.append({"name": name, "value": value})
    truncated = getattr(message.policy, "truncated", [])
    if truncated:
        recovered["truncated_headers"] = truncated
        warnings.append(
            {"code": "header_truncated", "message": "Header processing limit reached. Some fields were omitted."}
        )
    if warnings:
        recovered["processing_errors"] = warnings
    lookup: dict[str, list[str]] = {}
    for header in headers:
        lookup.setdefault(header["name"].lower(), []).append(header["value"])
    authentication = str(message.get("Authentication-Results", ""))
    auth = _parse_authentication_results(authentication)
    return {
        **recovered,
        "headers": headers,
        "headers_map": lookup,
        "headers_available": bool(headers),
        "received_headers": [str(value) for value in message.get_all("Received", [])],
        "reply_to": str(message.get("Reply-To", "")),
        "return_path": str(message.get("Return-Path", "")),
        "x_mailer": str(message.get("X-Mailer", "")),
        "x_originating_ip": str(message.get("X-Originating-IP", "")),
        "authentication_results": authentication,
        "spf_result": auth.get("spf", ""),
        "dkim_result": auth.get("dkim", ""),
        "dmarc_result": auth.get("dmarc", ""),
    }


def _parse_authentication_results(header_value: str) -> dict[str, str]:
    """Parse an Authentication-Results header into spf/dkim/dmarc results."""
    results: dict[str, str] = {}
    if not header_value:
        return results
    for proto in ("spf", "dkim", "dmarc"):
        match = re.search(rf"{proto}=(\w+)", header_value, re.IGNORECASE)
        if match:
            results[proto] = match.group(1).lower()
    return results


def parse_eml_from_base64(content_b64: str) -> dict[str, Any]:
    """Parse a base64-encoded .eml file and extract structured data."""
    raw_bytes = base64.b64decode(content_b64, validate=True)
    msg = email.message_from_bytes(raw_bytes, policy=BoundedEmailPolicy())

    result: dict[str, Any] = {
        "subject": msg.get("Subject", ""),
        "from": msg.get("From", ""),
        "to": msg.get("To", ""),
        "cc": msg.get("Cc", ""),
        "date": msg.get("Date", ""),
        "message_id": msg.get("Message-ID", ""),
        "content_type": msg.get_content_type(),
        "body_plain": "",
        "body_html": "",
        "urls": [],
        "nested_attachments": [],
    }
    result.update(_header_evidence(msg))
    for field in ("from", "to", "cc", "reply_to"):
        if f"{field}_addresses" in result:
            result[field] = result["headers_map"][field.replace("_", "-")][0]
    bodies: dict[str, list[str]] = {"body_plain": [], "body_html": []}
    _extract_eml_parts(cast(EmailMessage, msg), result, bodies)
    for key, sections in bodies.items():
        result[key] = "\n".join(sections)

    # Extract URLs from both HTML and plain-text bodies
    result["urls"] = _extract_urls(result["body_html"], result["body_plain"])

    return result


def _msg_text(value: Any, default: str = "") -> str:
    """Remove MSG string terminators from metadata without changing evidence bytes."""
    return value.rstrip("\x00") if isinstance(value, str) else default


def _decode_html_strict(raw: bytes, encoding: str) -> str | None:
    try:
        return raw.decode(encoding)
    except UnicodeError:
        return None
    except LookupError:
        return None


def _decode_msg_html(raw: bytes | None, message: Any) -> tuple[str, str | None]:
    if not raw:
        return "", None
    # BOMs take precedence over declarations, including UTF-32 before UTF-16.
    for marker, encoding in (
        (codecs.BOM_UTF32_LE, "utf-32"),
        (codecs.BOM_UTF32_BE, "utf-32"),
        (codecs.BOM_UTF8, "utf-8-sig"),
        (codecs.BOM_UTF16_LE, "utf-16"),
        (codecs.BOM_UTF16_BE, "utf-16"),
    ):
        if raw.startswith(marker):
            try:
                return raw.decode(encoding), None
            except UnicodeError:
                return raw.decode(encoding, errors="replace"), "MSG HTML contains invalid encoded characters."
    # Some MSG HTML streams are UTF-16 without a BOM or an ASCII-readable meta tag.
    if raw.startswith((b"<\x00", b"\x00<")):
        encoding = "utf-16-le" if raw.startswith(b"<\x00") else "utf-16-be"
        try:
            return raw.decode(encoding), None
        except UnicodeError:
            return raw.decode(encoding, errors="replace"), "MSG HTML contains invalid encoded characters."
    encodings = []
    warning = None
    for tag in re.findall(rb"<meta\b[^>]*>", raw[:8192], re.IGNORECASE):
        if match := re.search(rb"""charset\s*=\s*["']?\s*([\w.:-]+)""", tag, re.IGNORECASE):
            encodings.append(match[1].decode("ascii"))
            break
    if encodings:
        decoded = _decode_html_strict(raw, encodings[0])
        if decoded is not None:
            return decoded, None
        else:
            warning = "MSG HTML encoding could not be decoded as declared; recovered content may be incomplete."
    get_property = getattr(message, "getPropertyVal", None)
    codepage = get_property("3FDE0003") if callable(get_property) else None
    if isinstance(codepage, int) and codepage > 0:
        encodings.append({65001: "utf-8", 1200: "utf-16-le", 1201: "utf-16-be"}.get(codepage, f"cp{codepage}"))
    fallback = getattr(message, "stringEncoding", None)
    if isinstance(fallback, str) and not fallback.lower().startswith("utf-16"):
        encodings.append(fallback)
    encodings.append("utf-8")
    for encoding in dict.fromkeys(encodings):
        decoded = _decode_html_strict(raw, encoding)
        if decoded is not None:
            return decoded, warning
        else:
            warning = "MSG HTML encoding could not be decoded as declared; recovered content may be incomplete."
    return raw.decode("utf-8", errors="replace"), warning


def _msg_attachment(msg, directory):
    from extract_msg.attachments import initStandardAttachment
    from extract_msg.enums import AttachmentType

    # The standard constructor opens nested messages eagerly, including their RTF.
    if msg.exists([directory, "__substg1.0_3701000D", "__properties_version1.0"]):
        return SimpleNamespace(
            type=AttachmentType.MSG,
            longFilename=msg.getStringStream([directory, "__substg1.0_3707"]),
            shortFilename=msg.getStringStream([directory, "__substg1.0_3704"]),
        )
    return initStandardAttachment(msg, directory)


def _open_msg(data: bytes) -> Any:
    import extract_msg
    from extract_msg.enums import ErrorBehavior

    class BoundedMessage(extract_msg.Message):
        # Message.__init__ may access body immediately. Guard the stream before opening.
        rtf_warning: str | None = None

        @cached_property
        def rtfBody(self):  # noqa: N802
            compressed = self.compressedRtf
            if not compressed:
                return None
            self.rtf_warning = "MSG RTF was invalid or exceeded the processing limit."
            if len(compressed) > 64 * 1024:
                return None
            try:
                raw = super().rtfBody
            except Exception:
                return None
            if not raw or len(raw) > 256 * 1024:
                return None
            raw = raw.rstrip(b"\x00 \r\n\t")
            if not raw.endswith(b"}"):
                return None
            self.rtf_warning = None
            return raw

        def deencapsulateBody(self, rtfBody, bodyType):  # noqa: N802, N803
            try:
                return super().deencapsulateBody(rtfBody, bodyType)
            except Exception:
                self.rtf_warning = "Could not recover the MSG RTF body."
                return None

    return BoundedMessage(
        io.BytesIO(data), initAttachment=_msg_attachment, errorBehavior=ErrorBehavior.ATTACH_SUPPRESS_ALL
    )


def _msg_addresses(msg: Any, result: dict[str, Any], headers: email.message.Message) -> None:
    # For delegated mail, Sender/5D01 identifies the delegate, From/5D02 the represented author.
    authors = result.get("from_addresses") or _header_addresses(headers.get("From"))
    if authors:
        result["from_addresses"] = list(dict.fromkeys(authors))
        result["from"] = result["headers_map"]["from"][0]
    elif callable(getattr(msg, "getStringStream", None)):
        represented = _msg_text(msg.getStringStream("__substg1.0_5D02"))
        if "@" in represented:
            result["from_addresses"] = [represented]
            if "@" in result["from"]:
                result["from"] = represented
        else:
            sender = _msg_text(msg.getStringStream("__substg1.0_5D01"))
            if "@" in sender:
                result["from_addresses"] = [sender]
    recipients = getattr(msg, "recipients", None) or []
    for field in ("to", "cc"):
        addresses = []
        for recipient in recipients:
            if getattr(recipient.type, "name", "") != field.upper():
                continue
            address = _msg_text(getattr(recipient, "smtpAddress", None)) or _msg_text(recipient.email)
            if "@" in address and address not in addresses:
                addresses.append(address)
        if addresses:
            result[field + "_addresses"] = addresses
        result[field] = result[field].replace(";", ",")


def parse_msg_from_base64(content_b64: str) -> dict[str, Any]:
    """Parse a base64-encoded .msg file and extract structured data."""
    try:
        msg = _open_msg(base64.b64decode(content_b64, validate=True))
    except ImportError:
        logger.warning("extract-msg not installed, skipping MSG parsing")
        raise RuntimeError("extract-msg is required for MSG parsing")

    try:
        # extract-msg's .header can synthesize headers from MAPI properties. Only
        # expose the transport header stream as original header evidence.
        transport = _msg_text(getattr(msg, "headerText", None))
        transport = transport.removeprefix("Microsoft Mail Internet Headers Version 2.0").lstrip()
        headers = email.message_from_string(transport, policy=BoundedEmailPolicy()) if transport else EmailMessage()
        native_html = msg.getStream("__substg1.0_10130102") if callable(getattr(msg, "getStream", None)) else None
        plain = msg.body or ""
        html, html_error = _decode_msg_html(
            native_html if isinstance(native_html, bytes) and native_html else msg.htmlBody, msg
        )
        message_id = _msg_text(msg.messageId)

        result: dict[str, Any] = {
            "subject": _msg_text(msg.subject),
            "from": _msg_text(msg.sender),
            "to": _msg_text(msg.to),
            "cc": _msg_text(msg.cc),
            "date": msg.date.isoformat() if isinstance(msg.date, datetime) else "",
            "message_id": message_id,
            "body_plain": plain,
            "body_html": html,
            "body_html_source": ("native" if native_html else "derived") if html else "absent",
            "urls": [],
            "nested_attachments": [],
        }
        result.update(_header_evidence(headers))
        _msg_addresses(msg, result, headers)
        rtf_error = _msg_text(getattr(msg, "rtf_warning", None))
        if not plain and not html and getattr(msg, "compressedRtf", None):
            rtf_error = rtf_error or "No text or HTML could be recovered from MSG RTF."
        if rtf_error:
            result.setdefault("processing_errors", []).append({"code": "rtf_body_unavailable", "message": rtf_error})
        if html_error:
            result.setdefault("processing_errors", []).append(_warning(html_error))

        for att in msg.attachments:
            att_name = (
                _msg_text(getattr(att, "longFilename", None))
                or _msg_text(getattr(att, "shortFilename", None))
                or "unknown"
            )
            kind = getattr(getattr(att, "type", None), "name", "")
            if kind in {"MSG", "SIGNED_EMBEDDED"}:
                result["nested_attachments"].append(
                    {"name": att_name, "size": None, "sha256": None, "nested_email": True}
                )
                continue
            if kind in {"WEB", "UNSUPPORTED", "UNKNOWN"}:
                result["nested_attachments"].append(
                    {
                        "name": att_name,
                        "size": None,
                        "sha256": None,
                        "skipped": "reference_attachment" if kind == "WEB" else "unsupported_attachment",
                    }
                )
                continue
            try:
                att_data = getattr(att, "data", None)
            except NotImplementedError:
                att_data = None
            if not isinstance(att_data, bytes):
                result["nested_attachments"].append(
                    {
                        "name": att_name,
                        "size": None,
                        "sha256": None,
                        "processing_error": "Attachment data is unavailable as original bytes",
                    }
                )
                continue
            result["nested_attachments"].append(
                {
                    "name": att_name,
                    "content_type": _msg_text(getattr(att, "mimetype", None)) or "application/octet-stream",
                    "size": len(att_data),
                    "sha256": hashlib.sha256(att_data).hexdigest(),
                }
            )

        # Extract URLs from both HTML and plain-text bodies
        result["urls"] = _extract_urls(result["body_html"], result["body_plain"])
    finally:
        msg.close()

    return result
