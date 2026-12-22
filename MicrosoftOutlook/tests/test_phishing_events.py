import json
from copy import deepcopy

from sekoia_automation.constants import EVENT_BYTES_MAX_SIZE

from microsoft_outlook_modules.phishing_events import build_evidence_events


def report():
    return {
        "id": "report-id",
        "collection_mailbox": "reports@example.com",
        "event_type": "microsoft_graph_mail_phishing_report",
        "received_datetime": "2026-11-10T12:56:55Z",
        "processing_errors": [],
        "eml_parsed_data": [
            {
                "subject": 'A "quoted" subject',
                "from": '"Doe, Jane" <jane@example.com>',
                "to": '"Doe, John" <john@example.com>, other@example.com',
                "message_id": "<original@example.com>",
                "source_attachment_id": "attachment-1",
                "source_sha256": "a" * 64,
                "source_mail_id": "report-id",
                "urls": [
                    "https://nam01.safelinks.protection.outlook.com/?url=https%3A%2F%2Fexample.com%2Fx%3Fa%3D1%26b%3D2",
                    "https://example.com/x?a=1&b=2",
                ],
                "nested_attachments": [{"name": 'quote"\\é.txt', "size": 143, "sha256": "b" * 64}],
            }
        ],
    }


def test_multiple_originals_are_isolated_and_retry_identifiers_are_stable():
    raw = report()
    second = deepcopy(raw["eml_parsed_data"][0])
    second.update(subject="Second", source_attachment_id="attachment-2", message_id="<second@example.com>")
    raw["eml_parsed_data"].append(second)
    events = [json.loads(event) for event in build_evidence_events(raw, scope="tenant")]
    assert len(events) == 2
    assert [event["reported_email_index"] for event in events] == [0, 1]
    assert all(event["reported_email_count"] == 2 and len(event["eml_parsed_data"]) == 1 for event in events)
    assert events[0]["eml_parsed_data"][0]["subject"] != events[1]["eml_parsed_data"][0]["subject"]
    assert events[0]["report_event_id"] != events[1]["report_event_id"]
    assert build_evidence_events(raw, scope="tenant") == build_evidence_events(raw, scope="tenant")
    assert build_evidence_events(raw, scope="other-tenant") != build_evidence_events(raw, scope="tenant")
    raw["eml_parsed_data"].reverse()
    reordered = [json.loads(event) for event in build_evidence_events(raw, scope="tenant")]
    assert reordered[0]["report_event_id"] == events[1]["report_event_id"]


def test_malformed_safe_link_does_not_discard_other_destinations():
    raw = report()
    urls = ["https://nam01.safelinks.protection.outlook.com/?url=https%3A%2F%2F%5Bbroken", "https://example.com/"]
    raw["eml_parsed_data"][0]["urls"] = urls
    original = json.loads(build_evidence_events(raw, scope="tenant")[0])["eml_parsed_data"][0]
    assert original["urls"] == urls
    assert original["destination_urls"] == ["https://example.com/"]


def test_normalized_addresses_and_safe_links_preserve_raw_evidence():
    raw = report()
    before = deepcopy(raw)
    event = json.loads(build_evidence_events(raw, scope="tenant")[0])
    original = event["eml_parsed_data"][0]
    assert original["from_addresses"] == ["jane@example.com"]
    assert original["to_addresses"] == ["john@example.com", "other@example.com"]
    assert original["destination_urls"] == ["https://example.com/x?a=1&b=2"]
    assert original["attachment_files"][0]["file"]["name"] == 'quote"\\é.txt'
    assert raw == before


def test_safe_links_lookalikes_are_not_unwrapped():
    raw = report()
    urls = [
        "https://safelinks.protection.outlook.com.evil.example/?url=https%3A%2F%2Fexample.com",
        "https://x.safelinks.protection.outlook.com/?url=javascript%3Aalert(1)",
    ]
    raw["eml_parsed_data"][0]["urls"] = urls
    event = json.loads(build_evidence_events(raw, scope="tenant")[0])
    assert event["eml_parsed_data"][0]["destination_urls"] == urls


def test_no_originals_and_failed_or_partial_extractions_are_explicit():
    raw = report()
    raw["eml_parsed_data"] = []
    event = json.loads(build_evidence_events(raw, scope="tenant")[0])
    assert event["extraction_status"] == "no_embedded_email"
    assert event["reported_email_count"] == 0
    raw["processing_errors"] = [
        {"code": "attachment_processing_failed", "message": "Attachment unavailable", "attachment_id": "attachment-1"}
    ]
    assert json.loads(build_evidence_events(raw, scope="tenant")[0])["extraction_status"] == "failed"
    raw["eml_parsed_data"] = report()["eml_parsed_data"]
    assert json.loads(build_evidence_events(raw, scope="tenant")[0])["extraction_status"] == "partial"


def test_nested_unavailable_attachment_marks_incomplete_evidence():
    raw = report()
    raw["eml_parsed_data"][0]["nested_attachments"] = [{"name": "nested.msg", "processing_error": "Unavailable bytes"}]
    event = json.loads(build_evidence_events(raw, scope="tenant")[0])
    assert event["extraction_status"] == "partial"
    assert event["processing_errors"][0]["attachment_name"] == "nested.msg"


def test_oversized_evidence_retains_source_references_and_fits_sdk_limit():
    raw = report()
    original = raw["eml_parsed_data"][0]
    original["body_plain"] = "x" * 260000
    event = json.loads(build_evidence_events(raw, scope="tenant")[0])
    assert event["content_truncated"] and event["extraction_status"] == "partial"
    assert event["eml_parsed_data"][0]["source_attachment_id"] == "attachment-1"
    original["received_headers"] = ["x" * 260000]
    encoded = build_evidence_events(raw, scope="tenant")[0]
    assert len(encoded.encode()) <= EVENT_BYTES_MAX_SIZE
    event = json.loads(encoded)
    assert event["eml_parsed_data"][0]["source_sha256"] == "a" * 64
    assert event["processing_errors"]


def test_message_date_requires_an_explicit_timezone():
    raw = report()
    original = raw["eml_parsed_data"][0]
    for date in ("invalid", "2026-11-10T12:56:30", "Tue, 10 Nov 2026 12:56:30 -0000"):
        original["date"] = date
        parsed = json.loads(build_evidence_events(raw, scope="tenant")[0])["eml_parsed_data"][0]
        assert "origination_timestamp" not in parsed
        assert parsed["date"] == date
    original["date"] = "Tue, 10 Nov 2026 13:56:30 +0100"
    parsed = json.loads(build_evidence_events(raw, scope="tenant")[0])["eml_parsed_data"][0]
    assert parsed["origination_timestamp"] == "2026-11-10T13:56:30+01:00"


def test_original_warnings_are_isolated_and_return_path_is_not_sender():
    raw = report()
    first = raw["eml_parsed_data"][0]
    first.update(return_path="bounce@example.org", headers_map={"sender": ["Delegate <delegate@example.org>"]})
    raw["eml_parsed_data"].append(
        {"source_attachment_id": "other", "return_path": "bounce@example.org", "from": "Jane Doe"}
    )
    raw["processing_errors"] = [{"code": "body_decoding_warning", "message": "Lossy", "attachment_id": "attachment-1"}]
    a, b = map(json.loads, build_evidence_events(raw, scope="tenant"))
    assert a["extraction_status"] == "partial"
    assert a["eml_parsed_data"][0]["sender_addresses"] == ["delegate@example.org"]
    assert b["extraction_status"] == "complete"
    assert b["processing_errors"] == []
    assert b["eml_parsed_data"][0]["sender_addresses"] == b["eml_parsed_data"][0]["from_addresses"] == []


def test_truncated_report_without_original_keeps_status():
    for errors, status in (([], "no_embedded_email"), ([{"code": "bad", "message": "error"}], "failed")):
        for field in ("body_content", "subject"):
            raw = report() | {"eml_parsed_data": [], "processing_errors": errors, field: "x" * 260000}
            event = json.loads(build_evidence_events(raw, scope="tenant")[0])
            assert event["extraction_status"] == status
            assert event["content_truncated"]
            assert event["processing_errors"][-1]["code"] == "evidence_truncated"


def test_header_reduction_keeps_original_fields():
    raw = report()
    original = raw["eml_parsed_data"][0]
    values = ["x" * 8192] * 17
    original.update(headers_map={"x-test": values}, headers=[{"name": "X-Test", "value": value} for value in values])
    event = json.loads(build_evidence_events(raw, scope="tenant")[0])
    assert event["content_truncated"]
    reduced = event["eml_parsed_data"][0]
    assert reduced["subject"] == original["subject"]
    assert reduced["urls"] == original["urls"]
    assert "headers_map" not in reduced
    assert reduced["headers"] == original["headers"]


def test_unparsed_sibling_error_remains_available_as_metadata():
    raw = report()
    raw["attachments"] = [{"attachment_id": key} for key in ("unparsed", "attachment-1", "unrelated")]
    raw["processing_errors"] = [
        {"code": "attachment_processing_failed", "message": "Unavailable", "attachment_id": "unparsed"}
    ]
    event = json.loads(build_evidence_events(raw, scope="tenant")[0])
    assert event["extraction_status"] == "complete"
    assert event["processing_errors"] == []
    assert event["attachments"][0]["processing_errors"] == raw["processing_errors"]
    assert all("processing_errors" not in item for item in event["attachments"][1:])


def test_url_heavy_report_preserves_subject_and_whole_urls():
    raw = report()
    original = raw["eml_parsed_data"][0]
    original["urls"] = ["https://example.org/" + str(i) + "/" + "a" * 450 for i in range(600)]
    encoded = build_evidence_events(raw, scope="tenant")[0]
    assert len(encoded.encode()) <= EVENT_BYTES_MAX_SIZE
    event = json.loads(encoded)
    parsed = event["eml_parsed_data"][0]
    assert event["content_truncated"] and event["extraction_status"] == "partial"
    assert parsed["subject"] == original["subject"] and parsed["from"] == original["from"]
    assert 0 < len(parsed["urls"]) < 600
    assert parsed["urls"] == original["urls"][: len(parsed["urls"])]


def test_address_failure_preserves_raw_evidence():
    from unittest.mock import patch

    raw = report()
    with patch("microsoft_outlook_modules.phishing_events.getaddresses", side_effect=RecursionError):
        parsed = json.loads(build_evidence_events(raw, scope="tenant")[0])["eml_parsed_data"][0]
    assert parsed["from"] == raw["eml_parsed_data"][0]["from"]
    assert parsed["from_addresses"] == []
