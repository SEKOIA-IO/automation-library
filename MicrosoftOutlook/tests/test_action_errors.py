"""Validate analyst-visible errors and reliable playbook outcomes through the SDK."""

import json
import logging
from pathlib import Path
from unittest.mock import Mock, patch

import jsonschema
import pytest
import requests
import sentry_sdk
from sentry_sdk.integrations.logging import LoggingIntegration

from microsoft_outlook_modules.action_delete_message import DeleteMessageAction
from microsoft_outlook_modules.action_download_attachments import DownloadAttachmentsAction
from microsoft_outlook_modules.action_export_message import ExportMessageAction
from microsoft_outlook_modules.action_extract_email import ExtractEmailAction
from microsoft_outlook_modules.action_forward_message import ForwardMessageAction
from microsoft_outlook_modules.action_get_message import GetMessageAction
from microsoft_outlook_modules.action_list_messages import ListMessagesAction
from microsoft_outlook_modules.action_move_message import MoveMessageAction
from microsoft_outlook_modules.action_search_messages import SearchMessagesAction
from microsoft_outlook_modules.action_send_message import SendMessageAction
from microsoft_outlook_modules.action_update_message import UpdateMessageAction
from microsoft_outlook_modules.errors import describe_error

CASES = [
    (DeleteMessageAction, "action_delete_message", {"message_id": "m"}),
    (DownloadAttachmentsAction, "action_download_attachments", {"message_id": "m"}),
    (ExportMessageAction, "action_export_message", {"message_id": "m"}),
    (ExtractEmailAction, "action_extract_email", {"message_id": "m"}),
    (ForwardMessageAction, "action_forward_message", {"message_id": "m", "recipients": ["recipient@example.com"]}),
    (GetMessageAction, "action_get_message", {"message_id": "m"}),
    (ListMessagesAction, "action_list_messages", {}),
    (MoveMessageAction, "action_move_message", {"message_id": "m", "destination_folder": "junkemail"}),
    (SearchMessagesAction, "action_search_messages", {"email_message_id": "<id@example.com>"}),
    (
        SendMessageAction,
        "action_send_message",
        {
            "sender": "sender@example.com",
            "from": "sender@example.com",
            "recipients": ["recipient@example.com"],
            "subject": "Test",
            "content": "Test",
        },
    ),
    (UpdateMessageAction, "action_update_message", {"message_id": "m", "subject": "Changed"}),
]


def execute(action, arguments):
    action._arguments = arguments
    with patch.object(action, "_send_request") as send:
        action.execute()
    return send.call_args.args[0]


def http_error(status):
    response = requests.Response()
    response.status_code = status
    response.url = "https://graph.microsoft.com/v1.0/users/u/messages/m"
    response._content = b'{"error":{"code":"BadRequest","message":"private-body-marker"}}'
    return requests.HTTPError("private-exception-marker", response=response)


def failing_client(exc):
    client = Mock()
    for name in ["get", "post", "delete", "patch", "request"]:
        getattr(client, name).side_effect = exc
    return client


@pytest.mark.parametrize("cls,name,args", CASES)
@pytest.mark.parametrize("blank_user", [False, True])
def test_all_actions_report_invalid_arguments_without_calling_graph(configured_action, cls, name, args, blank_user):
    action = configured_action(cls)
    client = Mock()
    action.__dict__["client"] = client
    payload = execute(action, {"user": " \t\n", **args} if blank_user else {})
    assert payload["results"]["outcome"] == "failed"
    assert payload["results"]["error_details"][0]["code"] == "invalid_arguments"
    assert "Invalid parameters" in payload["error"]
    assert "Traceback" not in payload["error"]
    assert client.mock_calls == []


@pytest.mark.parametrize(
    "cls,args",
    [
        (ListMessagesAction, {"folder": "\t "}),
        (MoveMessageAction, {"message_id": "m", "destination_folder": " \n"}),
    ],
)
def test_blank_folder_is_rejected_before_graph(configured_action, cls, args):
    action = configured_action(cls)
    client = Mock()
    action.__dict__["client"] = client
    payload = execute(action, {"user": "u", **args})
    assert payload["results"]["error_details"][0]["code"] == "invalid_arguments"
    assert client.mock_calls == []


@pytest.mark.parametrize(
    "identifiers",
    [
        {},
        {"email_message_id": "", "email_local_id": ""},
        {"email_message_id": None, "email_local_id": None},
        {"email_message_id": " \t", "email_local_id": "\n "},
    ],
)
def test_empty_search_identifiers_return_actionable_error_through_sdk(configured_action, identifiers):
    action = configured_action(SearchMessagesAction)
    client = Mock()
    action.__dict__["client"] = client
    payload = execute(action, {"user": "u", **identifiers})
    assert payload["results"]["outcome"] == "failed"
    assert payload["results"]["error_details"][0]["code"] == "invalid_arguments"
    assert "Either email_message_id or email_local_id" in payload["error"]
    assert "List messages in a folder" in payload["error"]
    assert "Unexpected error" not in payload["error"]
    assert "Traceback" not in payload["error"]
    assert client.mock_calls == []


def test_search_descriptor_allows_missing_identifier_to_reach_action_validation(configured_action):
    descriptor = json.loads((Path(__file__).parents[1] / "action_search_messages.json").read_text())
    arguments = {"user": "u"}
    jsonschema.validate(arguments, descriptor["arguments"])
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({}, descriptor["arguments"])
    action = configured_action(SearchMessagesAction)
    payload = execute(action, arguments)
    assert payload["error"].startswith("Invalid parameters:")
    assert "List messages in a folder" in payload["error"]


@pytest.mark.parametrize("cls,name,args", CASES)
@pytest.mark.parametrize(
    "status,code",
    [
        (400, "request_rejected"),
        (401, "authentication_failed"),
        (403, "access_denied"),
        (404, "not_found"),
        (409, "conflict"),
        (410, "resource_expired"),
        (429, "rate_limited"),
        (503, "service_unavailable"),
    ],
)
def test_all_actions_report_http_errors_without_response_body_or_traceback(
    configured_action, cls, name, args, status, code
):
    action = configured_action(cls)
    action.__dict__["client"] = failing_client(http_error(status))
    payload = execute(action, {"user": "u", **args})
    result = payload["results"]
    assert result["outcome"] in {"failed", "unknown"}
    assert result["error_details"][0]["code"] == code
    assert result["error_details"][0]["http_status"] == status
    assert payload["error"]
    encoded = json.dumps(payload)
    for forbidden in ["Traceback", "private-body-marker", "private-exception-marker"]:
        assert forbidden not in encoded
    descriptor = json.loads((Path(__file__).parents[1] / f"{name}.json").read_text())
    jsonschema.validate(result, descriptor["results"])


@pytest.mark.parametrize("cls,name,args", CASES)
@pytest.mark.parametrize("exception", [requests.Timeout, requests.ConnectionError])
def test_network_errors_are_safe_and_writes_are_not_blindly_retryable(configured_action, cls, name, args, exception):
    action = configured_action(cls)
    action.__dict__["client"] = failing_client(exception("private-network-marker"))
    payload = execute(action, {"user": "u", **args})
    uncertain = action.may_modify_data and cls is not MoveMessageAction  # Move fails while looking up destination.
    assert payload["results"]["outcome"] == ("unknown" if uncertain else "failed")
    detail = payload["results"]["error_details"][0]
    assert detail["retryable"] is not uncertain
    assert "private-network-marker" not in json.dumps(payload)
    assert "Traceback" not in payload["error"]


@pytest.mark.parametrize(
    "cls,name,args", [case for case in CASES if case[0] in {ExtractEmailAction, DownloadAttachmentsAction}]
)
@pytest.mark.parametrize("partial", [True, False])
def test_only_unrecoverable_attachment_errors_fail_the_sdk_action(configured_action, cls, name, args, partial):
    action = configured_action(cls)
    detail = {"code": "not_found", "message": "Attachment not found.", "retryable": False, "outcome_unknown": False}
    attachments = [{"attachment_id": "good", "file_path": "a.bin"}] if partial else []
    parsed = [{"subject": "Recovered original"}] if partial else []
    with patch(f"microsoft_outlook_modules.{name}.collect_attachments", return_value=(attachments, parsed, [detail])):
        payload = execute(action, {"user": "u", **args})
    assert payload["results"]["outcome"] == ("partial" if partial else "failed")
    assert payload["results"]["attachments"] == attachments
    assert bool(payload.get("error")) is not partial
    assert payload["results"]["error_details"] == [detail]


def test_unexpected_failure_has_a_safe_diagnostic_reference(configured_action):
    action = configured_action(GetMessageAction)
    action.__dict__["client"] = failing_client(RuntimeError("private-unexpected-marker"))
    payload = execute(action, {"user": "u", "message_id": "m"})
    detail = payload["results"]["error_details"][0]
    assert detail["code"] == "unexpected_error"
    assert detail["diagnostic_reference"] in payload["error"]
    assert detail["diagnostic_reference"] in payload["logs"]
    assert "private-unexpected-marker" not in json.dumps(payload)
    assert "Traceback" not in payload["error"]


def test_successful_reuse_does_not_keep_a_previous_validation_error(configured_action):
    action = configured_action(SearchMessagesAction)
    assert action.run({"user": "u"})["outcome"] == "failed"
    client = Mock()
    response = requests.Response()
    response.status_code = 200
    response._content = b'{"value":[]}'
    client.get.return_value = response
    action.__dict__["client"] = client
    assert action.run({"user": "u", "email_message_id": "id@example.com"})["outcome"] == "succeeded"
    assert not action.error_message


def test_oauth_bad_request_is_authentication_failure():
    error = http_error(400)
    error.response.url = "https://login.microsoftonline.com/tenant/oauth2/v2.0/token"
    assert describe_error(error)["code"] == "authentication_failed"


@pytest.mark.parametrize(
    "scenario,outcome",
    [
        ("verified", "succeeded"),
        ("mismatch", "partial"),
        ("verification_timeout", "partial"),
        ("missing_id", "partial"),
        ("move_timeout", "unknown"),
        ("move_forbidden", "failed"),
    ],
)
def test_move_sdk_error_preserves_execution_and_verification_state(configured_action, scenario, outcome):
    action = configured_action(MoveMessageAction)
    action.__dict__["client"] = Mock()
    graph = Mock()
    graph.folder.return_value = {"id": "junk", "displayName": "Junk Email"}
    if scenario == "move_timeout":
        graph.json.side_effect = requests.Timeout("private-move-marker")
    elif scenario == "move_forbidden":
        graph.json.side_effect = http_error(403)
    else:
        verification = (
            requests.Timeout("private-verification-marker")
            if scenario == "verification_timeout"
            else {"parentFolderId": "inbox" if scenario == "mismatch" else "junk"}
        )
        graph.json.side_effect = [{} if scenario == "missing_id" else {"id": "new"}, verification]
    with patch("microsoft_outlook_modules.action_move_message.MailGraph", return_value=graph):
        payload = execute(action, {"user": "u", "message_id": "old", "destination_folder": "junkemail"})
    result = payload["results"]
    assert result["outcome"] == outcome
    assert bool(payload.get("error")) is (outcome in {"unknown", "failed"})
    assert result["execution_status"] == ("failed_or_unknown" if scenario.startswith("move_") else "succeeded")
    assert all(not error["retryable"] for error in result["error_details"])
    assert "private-" not in json.dumps(payload)
    assert graph.json.call_count <= 2


def test_scan_budget_exhaustion_keeps_results_but_marks_search_partial(configured_action):
    action = configured_action(SearchMessagesAction)
    response = requests.Response()
    response.status_code = 400
    response._content = b'{"error":{"code":"InefficientFilter"}}'
    client = Mock()
    client.get.return_value = response
    action.__dict__["client"] = client
    with patch.object(
        action,
        "_search_messages_fallback",
        return_value={
            "value": [{"id": "found", "internetMessageId": "<id@example.com>"}],
            "fallback_has_more": True,
            "scan_limit_reached": True,
        },
    ):
        payload = execute(action, {"user": "u", "email_message_id": "id@example.com"})
    assert payload["results"]["outcome"] == "partial"
    assert payload["results"]["message_ids"] == ["found"]
    assert payload["results"]["error_details"][0]["code"] == "incomplete_results"
    assert not payload.get("error")


@pytest.mark.parametrize(
    "status,expected_code,retryable",
    [
        (400, "authentication_failed", False),
        (401, "authentication_failed", False),
        (403, "authentication_failed", False),
        (429, "rate_limited", True),
        (500, "service_unavailable", True),
        (502, "service_unavailable", True),
        (503, "service_unavailable", True),
    ],
)
def test_oauth_transient_failures_are_distinct_from_invalid_credentials(status, expected_code, retryable):
    response = requests.Response()
    response.status_code = status
    response.url = "https://login.microsoftonline.com/tenant/oauth2/v2.0/token"
    detail = describe_error(requests.HTTPError(response=response))
    assert detail["code"] == expected_code
    assert detail["retryable"] is retryable
    assert detail["outcome_unknown"] is False


@pytest.mark.parametrize("may_modify", [False, True])
def test_unclassified_request_failure_preserves_write_uncertainty(may_modify):
    detail = describe_error(requests.RequestException("private context"), may_modify=may_modify)
    assert detail["code"] == "request_failed"
    assert detail["outcome_unknown"] is may_modify
    assert not detail["retryable"]
    assert "private context" not in json.dumps(detail)


def test_invalid_retry_header_is_reported_without_its_value():
    detail = describe_error(requests.exceptions.InvalidHeader("private retry value"))
    assert detail["code"] == "retry_delay_exceeded"
    assert detail["retryable"]
    assert "private retry value" not in json.dumps(detail)


@pytest.mark.parametrize("body", [b"<html>private context</html>", b'{"error":"private context"}'])
def test_malformed_graph_error_does_not_leak_the_response(configured_action, body, caplog):
    response = requests.Response()
    response.status_code = 400
    response._content = body
    with pytest.raises(requests.HTTPError, match="BadRequest") as error:
        configured_action(SearchMessagesAction).handle_response(response)
    detail = describe_error(error.value)
    assert detail["code"] == "request_rejected"
    assert "graph_error_code" not in detail
    assert "private context" not in caplog.text + json.dumps(detail)


@pytest.mark.parametrize("candidate", ["ErrorInvalidRecipients", "private address@example.org"])
def test_graph_diagnostics_retain_only_safe_error_code(candidate, caplog):
    response = requests.Response()
    response.status_code = 400
    response.request = requests.Request("POST", "https://graph.microsoft.com/").prepare()
    response._content = json.dumps({"error": {"code": candidate, "message": "sensitive content"}}).encode()
    detail = describe_error(requests.HTTPError(response=response), may_modify=True)
    assert detail.get("graph_error_code") == (
        "ErrorInvalidRecipients" if candidate == "ErrorInvalidRecipients" else None
    )
    assert "POST HTTP 400" in caplog.text
    for private in ("sensitive content", "address@example.org"):
        assert private not in caplog.text + json.dumps(detail)


@pytest.mark.parametrize("status,host", [(429, "graph.microsoft.com"), (503, "login.microsoftonline.com")])
def test_pre_execution_rejections_are_retryable_for_writes(status, host):
    response = requests.Response()
    response.status_code = status
    response.url = f"https://{host}/"
    detail = describe_error(requests.HTTPError(response=response), may_modify=True)
    assert detail["retryable"] and not detail["outcome_unknown"]


@pytest.mark.parametrize("user", ["guest#EXT#@tenant.test", "guest%23EXT%23@tenant.test"])
@pytest.mark.parametrize(
    "cls,method,path",
    [
        (GetMessageAction, "GET", "messages/m"),
        (SearchMessagesAction, "GET", "messages"),
        (DeleteMessageAction, "DELETE", "messages/m"),
        (ForwardMessageAction, "POST", "messages/m/forward"),
        (UpdateMessageAction, "PATCH", "messages/m"),
        (SendMessageAction, "POST", "sendMail"),
    ],
)
def test_graph_actions_encode_guest_mailbox_once(configured_action, requests_mock, cls, method, path, user):
    action = configured_action(cls)
    action.__dict__["client"] = requests.Session()
    args = next(args for action_cls, _, args in CASES if action_cls is cls)
    url = f"https://graph.microsoft.com/v1.0/users/guest%23EXT%23@tenant.test/{path}"
    body = {"value": [{"id": "m"}]} if cls is SearchMessagesAction else {"id": "m"}
    request = requests_mock.register_uri(method, url, json=body)
    payload = execute(action, {"user": user, **args})
    assert payload["results"]["outcome"] == "succeeded"
    assert request.call_count == 1
    assert request.last_request.url.partition("?")[0] == url


def test_unexpected_error_emits_one_sentry_event(configured_action):
    events = []

    def collect_event(event, _hint):
        events.append(event)
        return None  # Drop the event before transport.

    # Other tests call run() directly, leaving SDK action handlers on the root logger.
    # Exercise one full SDK lifecycle with just its own handler.
    with patch.object(logging.getLogger(), "handlers", [logging.NullHandler()]), sentry_sdk.new_scope() as scope:
        action = configured_action(GetMessageAction)
        action.__dict__["client"] = failing_client(RuntimeError("private-unexpected-marker"))
        client = sentry_sdk.Client(
            dsn="",
            default_integrations=False,
            integrations=[LoggingIntegration()],
            before_send=collect_event,
        )
        scope.set_client(client)
        try:
            payload = execute(action, {"user": "u", "message_id": "m"})
            detail = payload["results"]["error_details"][0]
        finally:
            client.close()
    assert detail["diagnostic_reference"] in payload["logs"]
    assert len(events) == 1
    assert events[0]["level"] == "error"
    assert detail["diagnostic_reference"] in events[0]["message"]
    assert "private-unexpected-marker" not in events[0]["message"]


def test_list_messages_nullable_subject_matches_schema(configured_action, requests_mock):
    action = configured_action(ListMessagesAction)
    action.__dict__["client"] = requests.Session()
    folder = "https://graph.microsoft.com/v1.0/users/u/mailFolders/inbox"
    requests_mock.get(folder, json={"id": "inbox", "displayName": "Inbox"})
    requests_mock.get(folder + "/messages", json={"value": [{"id": "m", "subject": None}]})
    payload = execute(action, {"user": "u"})
    result = payload["results"]
    assert result["outcome"] == "succeeded"
    assert result["messages"][0]["subject"] is None
    descriptor = json.loads((Path(__file__).parents[1] / "action_list_messages.json").read_text())
    jsonschema.validate(result, descriptor["results"])


def test_invalid_utf8_graph_identifier_is_an_input_error(configured_action, requests_mock):
    action = configured_action(DeleteMessageAction)
    result = action.run({"user": "mailbox@example.org", "message_id": "a%FFb"})
    assert result["outcome"] == "failed"
    detail = result["error_details"][0]
    assert detail["code"] == "invalid_arguments"
    assert "Graph identifier" in detail["message"]
    assert not requests_mock.called
