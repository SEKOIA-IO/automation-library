"""Regression coverage for evidence retrieval, Graph semantics and SDK execution."""

import base64
import hashlib
import json
from pathlib import Path
from unittest.mock import Mock, patch

import jsonschema
import pytest
import requests
import requests_mock
from requests.exceptions import InvalidHeader

from microsoft_outlook_modules.action_download_attachments import DownloadAttachmentsAction
from microsoft_outlook_modules.action_extract_email import ExtractEmailAction
from microsoft_outlook_modules.action_list_messages import ListMessagesAction
from microsoft_outlook_modules.action_move_message import MoveMessageAction
from microsoft_outlook_modules.action_search_messages import SearchMessagesAction
from microsoft_outlook_modules.attachments import collect_attachments
from microsoft_outlook_modules.client import ApiClient
from microsoft_outlook_modules.client.retry import Retry, retry_deadline
from microsoft_outlook_modules.errors import AttachmentError
from microsoft_outlook_modules.graph import MAX_ATTACHMENT_SIZE, MailGraph
from microsoft_outlook_modules.message_ids import message_id_forms


@pytest.mark.parametrize("value", ["Mixed+Case@example.com", "<Mixed+Case@example.com>", " <Mixed+Case@example.com> "])
def test_message_id_keeps_case_and_normalizes_wrappers(value):
    assert message_id_forms(value) == ("<Mixed+Case@example.com>", "Mixed+Case@example.com")


@pytest.mark.parametrize("value", ["", " ", "a\nb"])
def test_invalid_message_id_is_rejected(value):
    with pytest.raises(ValueError):
        message_id_forms(value)


@pytest.mark.parametrize("value", ["Mixed+Case@example.com", "<Mixed+Case@example.com>"])
def test_search_checks_both_identifier_forms(configured_action, value):
    action = configured_action(SearchMessagesAction)
    action.__dict__["client"] = requests.Session()
    with requests_mock.Mocker() as mock:
        mock.get("https://graph.microsoft.com/v1.0/users/1111/messages", json={"value": []})
        result = action.run({"user": "1111", "email_message_id": value})
        assert mock.last_request.qs["$filter"] == [
            "(internetmessageid eq '<mixed+case@example.com>' or internetmessageid eq 'mixed+case@example.com')"
        ]
        # requests_mock.qs lowercases by default; inspect the actual URL for original case.
        assert "Mixed%2BCase" in mock.last_request.url
        assert result["query_value"] == "<Mixed+Case@example.com>"


@pytest.mark.parametrize("parent,status", [("junk-id", "verified"), ("inbox-id", "mismatch")])
def test_move_uses_returned_id_for_independent_verification(configured_action, parent, status):
    action = configured_action(MoveMessageAction)
    action.__dict__["client"] = requests.Session()
    with requests_mock.Mocker() as mock:
        mock.get(
            "https://graph.microsoft.com/v1.0/users/u/mailFolders/junkemail",
            json={"id": "junk-id", "displayName": "Junk Email"},
        )
        mock.post("https://graph.microsoft.com/v1.0/users/u/messages/old/move", json={"id": "new"})
        mock.get("https://graph.microsoft.com/v1.0/users/u/messages/new", json={"id": "new", "parentFolderId": parent})
        result = action.run(
            {"user": " u\t", "message_id": {"message_id": "old"}, "destination_folder": "\tjunkemail "}
        )
        assert mock.request_history[1].json() == {"destinationId": "junk-id"}
        assert result["execution_status"] == "succeeded"
        assert result["message_id"] == "new"
        assert result["verification_status"] == status


@pytest.mark.parametrize("failure_stage", ["move", "verification", "missing_id"])
def test_move_never_confuses_execution_and_verification_failures(configured_action, failure_stage):
    action = configured_action(MoveMessageAction)
    action.__dict__["client"] = requests.Session()
    with requests_mock.Mocker() as mock:
        mock.get(
            "https://graph.microsoft.com/v1.0/users/u/mailFolders/junkemail",
            json={"id": "junk-id", "displayName": "Junk Email"},
        )
        if failure_stage == "move":
            mock.post("https://graph.microsoft.com/v1.0/users/u/messages/old/move", exc=requests.Timeout)
        else:
            mock.post(
                "https://graph.microsoft.com/v1.0/users/u/messages/old/move",
                json={} if failure_stage == "missing_id" else {"id": "new"},
            )
            mock.get("https://graph.microsoft.com/v1.0/users/u/messages/new", exc=requests.Timeout)
        result = action.run({"user": "u", "message_id": "old", "destination_folder": "junkemail"})
        assert result["execution_status"] == ("failed_or_unknown" if failure_stage == "move" else "succeeded")
        assert result["verification_status"] == ("not_performed" if failure_stage == "move" else "unknown")
        assert len(result["errors"]) == 1
        assert sum(request.method == "POST" for request in mock.request_history) == 1


def test_folder_search_escapes_odata_and_reports_partial_page(configured_action):
    action = configured_action(ListMessagesAction)
    action.__dict__["client"] = requests.Session()
    with requests_mock.Mocker() as mock:
        mock.get(
            "https://graph.microsoft.com/v1.0/users/u/mailFolders/inbox", json={"id": "folder", "displayName": "Inbox"}
        )
        mock.get(
            "https://graph.microsoft.com/v1.0/users/u/mailFolders/folder/messages",
            json={"value": [{"id": "one", "parentFolderId": "folder"}], "@odata.nextLink": "next"},
        )
        result = action.run(
            {
                "user": " u ",
                "folder": "\tinbox ",
                "subject_filter": "O'Brien",
                "sender_filter": "a@example.org",
                "only_unread": True,
                "timeframe_minutes": 30,
                "email_message_id": "Mixed@example.com",
                "max_messages_to_return": 1,
            }
        )
        query = mock.last_request.qs["$filter"][0]
        assert query.startswith("receiveddatetime ge ")
        assert "o''brien" in query
        assert "from/emailaddress/address eq 'a@example.org'" in query
        assert "isread eq false" in query
        assert "1900-" not in query
        assert "internetmessageid eq '<mixed@example.com>'" in query
        assert result["has_more"] is True
        assert result["messages"][0]["parent_folder_id"] == "folder"
        assert result["message_ids"] == ["one"]
        assert len(mock.request_history) == 2


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/v1.0/users/u/messages",
        "http://graph.microsoft.com/v1.0/users",
        "https://graph.microsoft.com.evil.example/v1.0/users",
        "https://graph.microsoft.com/beta/users",
    ],
)
def test_nextlink_cannot_redirect_authenticated_requests(url):
    graph = MailGraph(Mock())
    with pytest.raises(ValueError):
        graph.page(url)
    graph.session.request.assert_not_called()


def test_attachments_enforce_downloaded_size_even_without_metadata():
    graph = MailGraph(requests.Session())
    with requests_mock.Mocker() as mock:
        mock.get(
            "https://graph.microsoft.com/v1.0/users/u/messages/m/attachments/a/$value",
            content=b"x" * (MAX_ATTACHMENT_SIZE + 1),
        )
        with pytest.raises(ValueError, match="limit"):
            graph.attachment_bytes("u", "m", {"id": "a"})


def test_attachments_enforce_inline_size_and_strict_base64():
    graph = MailGraph(Mock())
    with pytest.raises(ValueError, match="limit"):
        graph.attachment_bytes("u", "m", {"size": MAX_ATTACHMENT_SIZE + 1})
    with pytest.raises(ValueError):
        graph.attachment_bytes("u", "m", {"contentBytes": "!not-base64!"})
    graph.session.request.assert_not_called()


def test_attached_message_raw_mime_has_hash_and_source_reference(sample_eml_b64):
    graph = MailGraph(requests.Session())
    raw = base64.b64decode(sample_eml_b64)
    with requests_mock.Mocker() as mock:
        mock.get(
            "https://graph.microsoft.com/v1.0/users/u/messages/m/attachments",
            json={
                "value": [
                    {"id": "a", "name": "", "contentType": None, "@odata.type": "#microsoft.graph.itemAttachment"}
                ]
            },
        )
        mock.get("https://graph.microsoft.com/v1.0/users/u/messages/m/attachments/a/$value", content=raw)
        attachments, parsed, errors = collect_attachments(graph, "u", "m", embedded_only=True)
    assert errors == []
    assert parsed[0]["message_id"] == "<original@evil.com>"
    assert parsed[0]["source_sha256"] == attachments[0]["sha256"] == hashlib.sha256(raw).hexdigest()
    assert parsed[0]["source_attachment_id"] == "a"


def test_one_bad_attachment_does_not_hide_other_evidence(sample_eml_b64):
    graph = Mock(spec=MailGraph)
    graph.attachments.return_value = [{"id": "a", "name": "bad.eml"}, {"id": "b", "name": "good.eml"}]
    graph.attachment_bytes.side_effect = [b"not an email", base64.b64decode(sample_eml_b64)]
    attachments, parsed, errors = collect_attachments(graph, "u", "m")
    assert len(attachments) == 2
    assert len(parsed) == 1
    assert errors[0]["attachment_id"] == "a"


def test_binary_download_is_not_misreported_as_email_parse_failure(configured_action, tmp_path):
    action = DownloadAttachmentsAction(module=configured_action(DownloadAttachmentsAction).module, data_path=tmp_path)
    action.__dict__["client"] = requests.Session()
    with requests_mock.Mocker() as mock:
        mock.get(
            "https://graph.microsoft.com/v1.0/users/u/messages/m/attachments",
            json={"value": [{"id": "a", "contentType": "application/octet-stream", "contentBytes": "AAH/"}]},
        )
        result = action.run({"user": "u", "message_id": "m"})
        assert result["errors"] == []
        assert (action.data_path / result["attachments"][0]["file_path"]).read_bytes() == bytes([0, 1, 255])


def test_download_keeps_small_attachment_when_next_file_exceeds_budget(tmp_path):
    graph = Mock()
    graph.attachments.return_value = [{"id": "small", "size": 1}, {"id": "large", "size": 1024 * 1024}]
    graph.attachment_chunks.return_value = [b"a"]
    files, _, errors = collect_attachments(graph, "u", "m", data_path=tmp_path, max_size_mb=1)
    graph.attachment_chunks.assert_called_once()
    assert (tmp_path / files[0]["file_path"]).read_bytes() == b"a"
    assert "file_path" not in files[1] and "sha256" not in files[1]
    assert len(errors) == 1 and errors[0]["attachment_id"] == "large"


def test_extract_skips_unrelated_text_without_downloading_it():
    graph = Mock()
    graph.attachments.return_value = [{"id": "a", "name": "notes.txt", "contentType": "text/plain"}]
    files, originals, errors = collect_attachments(graph, "u", "m", embedded_only=True)
    assert files[0]["name"] == "notes.txt"
    assert not originals and not errors
    graph.attachment_bytes.assert_not_called()


def test_graph_redirect_is_rejected_without_following_location(requests_mock):
    url = "https://graph.microsoft.com/v1.0/users/u/messages"
    requests_mock.get(url, status_code=302, headers={"Location": "https://other.example.com/"})
    with pytest.raises(ValueError, match="Unexpected redirect"):
        MailGraph(requests.Session()).page(url)
    assert requests_mock.call_count == 1


@pytest.mark.parametrize("content", [b"abc", b"abcd"])
def test_inline_attachment_enforces_budget_despite_underreported_size(content):
    # Three bytes fit the encoded length bound for two bytes, but exceed the decoded budget.
    attachment = {"size": 1, "contentBytes": base64.b64encode(content).decode("ascii")}
    graph = MailGraph(Mock())
    with pytest.raises(AttachmentError, match="remaining download budget"):
        list(graph.attachment_chunks("u", "m", attachment, limit=2))


def test_attachment_pagination_fails_explicitly_at_budget():
    graph = MailGraph(Mock())
    graph.page = Mock(return_value={"value": [], "@odata.nextLink": "https://graph.microsoft.com/v1.0/next"})
    with pytest.raises(RuntimeError, match="incomplete"):
        graph.attachments("u", "m")
    assert graph.page.call_count == 50


def test_unparseable_retry_delay_does_not_mask_the_http_error():
    response = requests.Response()
    response.status_code = 429
    response.headers["Retry-After"] = "invalid"
    with patch.object(Retry, "parse_retry_after", side_effect=ValueError):
        assert retry_deadline(requests.HTTPError(response=response)) is None


def test_large_retry_after_is_surfaced_not_shortened():
    response = Mock()
    response.getheader.return_value = "3600"
    with pytest.raises(InvalidHeader, match="budget"):
        Retry().get_retry_after(response)


def test_post_read_failures_are_not_retried_automatically():
    session = ApiClient(app_id="id", app_secret="fake", tenant_id="tenant")
    retry = session.get_adapter("https://").max_retries
    assert "POST" not in retry.allowed_methods
    assert "GET" in retry.allowed_methods


@pytest.mark.parametrize(
    "cls,name,args",
    [
        (ListMessagesAction, "action_list_messages", {"user": "u"}),
        (
            MoveMessageAction,
            "action_move_message",
            {"user": "u", "message_id": "old", "destination_folder": "junkemail"},
        ),
        (ExtractEmailAction, "action_extract_email", {"user": "u", "message_id": "old"}),
        (DownloadAttachmentsAction, "action_download_attachments", {"user": "u", "message_id": "old"}),
    ],
)
def test_new_actions_execute_through_real_sdk_and_match_result_schema(configured_action, cls, name, args):
    action = configured_action(cls)
    action.__dict__["client"] = requests.Session()
    action._arguments = args
    with requests_mock.Mocker() as mock:
        mock.get(
            "https://graph.microsoft.com/v1.0/users/u/mailFolders/inbox", json={"id": "inbox", "displayName": "Inbox"}
        )
        mock.get(
            "https://graph.microsoft.com/v1.0/users/u/mailFolders/junkemail",
            json={"id": "junk", "displayName": "Junk Email"},
        )
        mock.get("https://graph.microsoft.com/v1.0/users/u/mailFolders/inbox/messages", json={"value": []})
        mock.get("https://graph.microsoft.com/v1.0/users/u/messages/old/attachments", json={"value": []})
        mock.post("https://graph.microsoft.com/v1.0/users/u/messages/old/move", json={"id": "new"})
        mock.get("https://graph.microsoft.com/v1.0/users/u/messages/new", json={"parentFolderId": "junk"})
        with patch.object(action, "_send_request") as send:
            action.execute()
    payload = send.call_args.args[0]
    assert payload["status"] == "finished"
    assert "error" not in payload
    json.dumps(payload["results"])
    descriptor = json.loads((Path(__file__).parents[1] / f"{name}.json").read_text())
    jsonschema.validate(payload["results"], descriptor["results"])


@pytest.mark.parametrize("cls", [SearchMessagesAction, ListMessagesAction])
@pytest.mark.parametrize("identifier", ["a\nb", "a\rb"])
def test_invalid_identifier_is_an_sdk_error_without_traceback_or_graph_request(configured_action, cls, identifier):
    action = configured_action(cls)
    client = Mock()
    action.__dict__["client"] = client
    action._arguments = {"user": "u", "email_message_id": identifier}
    with patch.object(action, "_send_request") as send:
        action.execute()
    payload = send.call_args.args[0]
    assert payload["status"] == "finished"
    assert payload["error"].startswith("Invalid email_message_id:")
    assert "Traceback" not in payload["error"]
    assert "unexpected error" not in payload["error"]
    assert identifier not in payload["error"]
    assert payload["results"]["outcome"] == "failed"
    assert payload["results"]["error_details"][0]["code"] == "invalid_arguments"
    client.get.assert_not_called()
    client.request.assert_not_called()


def test_unknown_folder_returns_not_found(configured_action):
    action = configured_action(ListMessagesAction)
    action.__dict__["client"] = requests.Session()
    with requests_mock.Mocker() as mock:
        mock.get("https://graph.microsoft.com/v1.0/users/u/mailFolders/unknown", status_code=404)
        result = action.run({"user": "u", "folder": "unknown"})
    assert result["outcome"] == "failed"
    assert result["error_details"][0]["code"] == "not_found"


def test_move_verifies_new_id_without_repeating_post(configured_action):
    action = configured_action(MoveMessageAction)
    action.__dict__["client"] = requests.Session()
    root = "https://graph.microsoft.com/v1.0/users/u"
    with requests_mock.Mocker() as mock:
        mock.get(root + "/mailFolders/junkemail", json={"id": "junk", "displayName": "Junk"})
        post = mock.post(root + "/messages/old/move", json={"id": "new"})
        verify = mock.get(root + "/messages/new", json={"parentFolderId": "inbox"})
        result = action.run({"user": "u", "message_id": "old", "destination_folder": "junkemail"})
    assert post.call_count == verify.call_count == 1
    assert post.last_request.json() == {"destinationId": "junk"}
    assert result["verification_status"] == "mismatch"
    assert result["outcome"] == "partial"
    assert not action.error_message


def test_streamed_attachments_share_budget_and_skip_references(configured_action, tmp_path):
    action = DownloadAttachmentsAction(module=configured_action(DownloadAttachmentsAction).module, data_path=tmp_path)
    action.__dict__["client"] = requests.Session()
    root = "https://graph.microsoft.com/v1.0/users/u/messages/m/attachments"
    with requests_mock.Mocker() as mock:
        mock.get(
            root,
            json={
                "value": [
                    {"id": "ref", "@odata.type": "#microsoft.graph.referenceAttachment"},
                    {"id": "a", "name": "../unsafe.txt"},
                    {"id": "b"},
                ]
            },
        )
        mock.get(root + "/a/$value", content=b"evidence")
        mock.get(root + "/b/$value", content=bytes(1024 * 1024))
        result = action.run({"user": "u", "message_id": "m", "max_size_mb": 1})
        assert len(mock.request_history) == 3
    assert result["outcome"] == "partial" and not action.error_message
    ref, a, b = result["attachments"]
    assert ref["skipped"] == "reference_attachment"
    assert a["sha256"] == hashlib.sha256(b"evidence").hexdigest()
    assert a["size"] == 8 and "file_path" not in b
    assert list(tmp_path.iterdir()) == [tmp_path / a["file_path"]]
    assert (tmp_path / a["file_path"]).read_bytes() == b"evidence"
    schema = json.loads((Path(__file__).parents[1] / "action_download_attachments.json").read_text())
    jsonschema.validate(result, schema["results"])


def test_forwarded_message_is_metadata_not_a_failure(configured_action):
    action = configured_action(ExtractEmailAction)
    action.__dict__["client"] = requests.Session()
    root = "https://graph.microsoft.com/v1.0/users/u/messages/m/attachments"
    with requests_mock.Mocker() as mock:
        mock.get(root, json={"value": [{"id": "a", "name": "original.eml"}]})
        mock.get(
            root + "/a/$value",
            content=b"Subject: outer\r\nContent-Type: message/rfc822\r\n\r\nSubject: inner\r\n\r\nbody",
        )
        result = action.run({"user": "u", "message_id": "m"})
    assert result["outcome"] == "succeeded"
    assert result["parsed_emails"][0]["nested_attachments"][0]["nested_email"]
    schema = json.loads((Path(__file__).parents[1] / "action_extract_email.json").read_text())
    jsonschema.validate(result, schema["results"])


@pytest.mark.parametrize("value", ["<abc", "abc>", "<<x@example.org>>", "<a@example.org> (added by postmaster)", "<>"])
def test_unusual_message_id_is_passed_verbatim(value):
    from microsoft_outlook_modules.message_ids import message_id_filter

    assert message_id_forms(value) == (value,)
    assert message_id_filter(value) == f"(internetMessageId eq '{value}')"


@pytest.mark.parametrize("user", ["g#EXT#@t.com", "g%23EXT%23@t.com"])
def test_search_fallback_matches_unbracketed_id_for_guest_user(configured_action, user):
    action = configured_action(SearchMessagesAction)
    action.__dict__["client"] = requests.Session()
    with requests_mock.Mocker() as mock:
        mock.get(
            "https://graph.microsoft.com/v1.0/users/g%23EXT%23@t.com/messages",
            json={
                "value": [{"id": "one", "internetMessageId": "abc@x"}, {"id": "two", "internetMessageId": "abcd@x"}]
            },
        )
        result = action._search_messages_fallback(user, 5, False, internet_message_id="<abc@x>")
    assert [row["id"] for row in result["value"]] == ["one"]


@pytest.mark.parametrize("status", [404, 429])
def test_move_verification_error_does_not_repeat_the_move(configured_action, status):
    action = configured_action(MoveMessageAction)
    action.__dict__["client"] = requests.Session()
    root = "https://graph.microsoft.com/v1.0/users/u"
    with requests_mock.Mocker() as mock:
        mock.get(root + "/mailFolders/archive", json={"id": "archive", "displayName": "Archive"})
        post = mock.post(root + "/messages/old/move", json={"id": "new"})
        mock.get(root + "/messages/new", status_code=status)
        result = action.run({"user": "u", "message_id": "old", "destination_folder": "archive"})
    assert post.call_count == 1
    assert result["execution_status"] == "succeeded"
    assert result["verification_status"] == "unknown"
    assert result["outcome"] == "partial"
    assert not result["error_details"][0]["retryable"]


def test_extract_skips_oversized_generic_attachment_without_downloading():
    graph = Mock()
    graph.attachments.return_value = [{"id": "large", "name": "generic.bin", "size": MAX_ATTACHMENT_SIZE + 1}]
    attachments, originals, errors = collect_attachments(graph, "u", "m", embedded_only=True)
    assert attachments[0]["skipped"] == "too_large"
    assert not originals and not errors
    graph.attachment_bytes.assert_not_called()
