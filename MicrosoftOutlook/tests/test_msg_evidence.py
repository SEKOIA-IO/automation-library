import io
import json
import struct
from hashlib import sha256

import pytest
from extract_msg.ole_writer import OleWriter

from microsoft_outlook_modules.attachments import parse_embedded
from microsoft_outlook_modules.errors import AttachmentError
from microsoft_outlook_modules.phishing_events import build_evidence_events


def make_msg(embedded=False, headers="To: a@one.test, b@two.test\r\nCc: c@three.test, d@four.test\r\n"):
    """Build a real, synthetic Outlook compound file with a single MAPI attachment."""
    writer = OleWriter()
    writer.addEntry("__properties_version1.0", bytes(32))
    for tag, text in {
        "0037": "Subject",
        "001A": "IPM.Note",
        "1000": "Body",
        "007D": headers,
        "5D01": "author@one.test",
    }.items():
        writer.addEntry("__substg1.0_" + tag + "001E", text.encode("ascii"))
    root = "__attach_version1.0_#00000000/"
    writer.addEntry(root.rstrip("/"), storage=True)
    writer.addEntry("__nameid_version1.0", storage=True)
    for tag in ("0002", "0003", "0004"):
        writer.addEntry("__nameid_version1.0/__substg1.0_" + tag + "0102", b"")
    method = 5 if embedded else 1
    writer.addEntry(root + "__properties_version1.0", bytes(8) + struct.pack("<IIII", 0x37050003, 6, method, 0))
    writer.addEntry(root + "__substg1.0_3707001E", b"child.msg" if embedded else b"file.txt")
    if embedded:
        child = root + "__substg1.0_3701000D/"
        writer.addEntry(child.rstrip("/"), storage=True)
        writer.addEntry(child + "__properties_version1.0", bytes(24))
        writer.addEntry(child + "__substg1.0_001A001E", b"IPM.Note")
        writer.addEntry(child + "__substg1.0_0037001E", b"Nested")
        writer.addEntry(child + "__substg1.0_1000001E", b"Child body")
    else:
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
def test_large_headers_rejected_before_structured_decoding(headers, kind):
    raw = make_msg(headers=headers) if kind == "msg" else headers.encode()
    with pytest.raises(AttachmentError, match="headers exceed"):
        parse_embedded(raw, detected_format=kind)


@pytest.mark.parametrize("suffix", [bytes(32), bytes(2000)])
def test_corrupt_ole_is_an_attachment_error(suffix):
    with pytest.raises(AttachmentError):
        parse_embedded(bytes.fromhex("d0cf11e0a1b11ae1") + suffix)
