import io
import json
import struct
from hashlib import sha256

import pytest
from extract_msg.ole_writer import OleWriter

from microsoft_outlook_modules.attachments import parse_embedded
from microsoft_outlook_modules.errors import AttachmentError
from microsoft_outlook_modules.phishing_events import build_evidence_events


def make_msg(
    embedded=False,
    *,
    attachment_method=1,
    rtf=None,
    body="Body",
    headers="To: a@one.test, b@two.test\r\nCc: c@three.test, d@four.test\r\n",
):
    """Build a real, synthetic Outlook compound file with a single MAPI attachment."""
    writer = OleWriter()
    writer.addEntry("__properties_version1.0", bytes(32))
    if rtf is not None:
        writer.addEntry("__substg1.0_10090102", rtf)
    for tag, text in {
        "0037": "Subject",
        "001A": "IPM.Note",
        "1000": body,
        "007D": headers,
        "5D01": "author@one.test",
    }.items():
        if text is None:
            continue
        writer.addEntry("__substg1.0_" + tag + "001E", text.encode("ascii"))
    root = "__attach_version1.0_#00000000/"
    writer.addEntry(root.rstrip("/"), storage=True)
    writer.addEntry("__nameid_version1.0", storage=True)
    for tag in ("0002", "0003", "0004"):
        writer.addEntry("__nameid_version1.0/__substg1.0_" + tag + "0102", b"")
    method = 5 if embedded else attachment_method
    writer.addEntry(root + "__properties_version1.0", bytes(8) + struct.pack("<IIII", 0x37050003, 6, method, 0))
    writer.addEntry(root + "__substg1.0_3707001E", b"child.msg" if embedded else b"file.txt")
    if embedded:
        child = root + "__substg1.0_3701000D/"
        writer.addEntry(child.rstrip("/"), storage=True)
        writer.addEntry(child + "__properties_version1.0", bytes(24))
        writer.addEntry(child + "__substg1.0_001A001E", b"IPM.Note")
        writer.addEntry(child + "__substg1.0_0037001E", b"Nested")
        writer.addEntry(child + "__substg1.0_1000001E", b"Child body")
    elif method == 1:
        writer.addEntry(root + "__substg1.0_37010102", b"evidence")
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.mark.parametrize("embedded", [False, True])
def test_real_msg_recipient_and_attachment_evidence(embedded):
    parsed = parse_embedded(make_msg(embedded))
    event = json.loads(build_evidence_events({"id": "report", "eml_parsed_data": [parsed]}, scope="tenant")[0])
    assert event["extraction_status"] == "complete"
    original = event["eml_parsed_data"][0]
    assert original["to_addresses"] == ["a@one.test", "b@two.test"]
    assert original["cc_addresses"] == ["c@three.test", "d@four.test"]
    assert original["from_addresses"] == ["author@one.test"]
    assert original["body_html_source"] == "derived"
    assert original["headers_available"]
    attachment = original["nested_attachments"][0]
    if embedded:
        assert attachment["nested_email"] is True
        assert attachment["size"] is attachment["sha256"] is None
    else:
        assert attachment["name"] == "file.txt"
        assert attachment["size"] == 8
        assert attachment["sha256"] == sha256(b"evidence").hexdigest()


@pytest.mark.parametrize(
    "headers",
    [
        "Subject: " + "=?utf-8?q?a?= " * 1500,
        "To: " + "a@one.test, " * 2000,
        "Subject: x\r\n" + " " + ("a" * 8192) + "\r\n " + ("b" * 8192),
        ("X-Test: " + "x" * 8192 + "\r\n") * 33,
    ],
)
@pytest.mark.parametrize("kind", ["eml", "msg"])
def test_oversized_headers_preserve_the_original(headers, kind):
    raw = make_msg(headers=headers) if kind == "msg" else (headers + "\r\n\r\nBody").encode()
    original = parse_embedded(raw, detected_format=kind)
    assert original["processing_errors"][0]["code"] == "header_truncated"
    assert len(original["truncated_headers"][0]["value"]) <= 512
    assert "Body" in original["body_plain"]


@pytest.mark.parametrize("suffix", [bytes(32), bytes(2000)])
def test_corrupt_ole_is_an_attachment_error(suffix):
    with pytest.raises(AttachmentError):
        parse_embedded(bytes.fromhex("d0cf11e0a1b11ae1") + suffix)


@pytest.mark.parametrize("rtf", [b"invalid", b"x" * 65537])
def test_msg_rtf_failure_keeps_available_text(rtf):
    parsed = parse_embedded(make_msg(rtf=rtf))
    assert parsed["body_plain"] == "Body"
    assert parsed["processing_errors"][0]["code"] == "rtf_body_unavailable"


@pytest.mark.parametrize("body", [b"{\\rtf1 test", b"{\\rtf1 test}"])
def test_msg_rtf_without_recoverable_text_is_incomplete(body):
    from compressed_rtf import compress

    parsed = parse_embedded(make_msg(rtf=compress(body), body=None))
    assert parsed["processing_errors"][0]["code"] == "rtf_body_unavailable"
    assert parsed["subject"] == "Subject"


@pytest.mark.parametrize("method", [2, 6], ids=["by-reference", "ole-object"])
def test_unsupported_attachment_preserves_msg_evidence(method):
    parsed = parse_embedded(make_msg(attachment_method=method, body="See https://one.test/doc"))
    assert parsed["subject"] == "Subject"
    assert parsed["body_plain"] == "See https://one.test/doc"
    assert parsed["urls"] == ["https://one.test/doc"]
    assert parsed["nested_attachments"] == [
        {"name": "file.txt", "size": None, "sha256": None, "skipped": "unsupported_attachment"}
    ]


@pytest.mark.parametrize("size", [256 * 1024, 256 * 1024 + 1])
def test_rtf_decompressed_limit(size):
    from compressed_rtf import compress

    prefix = (
        rb"{\rtf1\ansi\ansicpg1252\fromhtml1 \deff0{\fonttbl{\f0\fswiss Arial;}}"
        rb"\viewkind4\uc1\pard\plain\f0\fs20 {\*\htmltag19 <html>}{\*\htmltag50 <body>}"
    )
    suffix = (
        rb'{\*\htmltag84 <a href="https://one.test/rtf">}Link{\*\htmltag92 </a>}'
        rb"{\*\htmltag58 </body>}{\*\htmltag27 </html>}}"
    )
    compressed = compress(prefix + b"a" * (size - len(prefix) - len(suffix)) + suffix)
    assert len(compressed) < 64 * 1024
    parsed = parse_embedded(make_msg(rtf=compressed, body=None))
    if size == 256 * 1024:
        assert "https://one.test/rtf" in parsed["urls"]
    else:
        assert parsed["processing_errors"][0]["code"] == "rtf_body_unavailable"
        assert not parsed["urls"]
