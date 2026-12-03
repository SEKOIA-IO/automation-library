import smtplib
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from smtp_modules import SMTPModule
from smtp_modules.models import SMTPModuleConfiguration
from smtp_modules.send_email import SendEmailAction


def _build_action(data_storage: str, **configuration) -> SendEmailAction:
    module = SMTPModule()
    module.configuration = SMTPModuleConfiguration(
        **{"host": "smtp.example.com", "sender": "alerts@example.com", **configuration}
    )
    action = SendEmailAction(module=module, data_path=Path(data_storage))
    action.log = MagicMock()
    action.error = MagicMock()
    return action


@patch("smtp_modules.client.smtplib.SMTP")
def test_send_email_starttls(mock_smtp_cls, data_storage):
    smtp = mock_smtp_cls.return_value
    smtp.send_message.return_value = {}
    Path(data_storage, "report.pdf").write_bytes(b"%PDF")
    action = _build_action(data_storage, username="user", password="secret")

    result = action.run(
        {
            "to": ["a@example.com"],
            "cc": ["b@example.com"],
            "bcc": ["c@example.com", "a@example.com"],
            "subject": "Alert",
            "body": "Hello",
            "html": "<p>Hello</p>",
            "attachments": ["report.pdf"],
        }
    )

    mock_smtp_cls.assert_called_once_with("smtp.example.com", 587, timeout=30)
    smtp.starttls.assert_called_once()
    smtp.login.assert_called_once_with("user", "secret")
    (message,) = smtp.send_message.call_args.args
    assert smtp.send_message.call_args.kwargs["to_addrs"] == ["a@example.com", "b@example.com", "c@example.com"]
    assert message["From"] == "alerts@example.com"
    assert message["To"] == "a@example.com"
    assert message["Cc"] == "b@example.com"
    assert message["Bcc"] is None
    assert message["Message-ID"].endswith("@example.com>")
    assert message.get_body(("plain",)).get_content().strip() == "Hello"
    assert message.get_body(("html",)).get_content().strip() == "<p>Hello</p>"
    (attachment,) = message.iter_attachments()
    assert attachment.get_filename() == "report.pdf"
    assert attachment.get_content_type() == "application/pdf"
    assert attachment.get_content() == b"%PDF"
    assert result == {"message_id": message["Message-ID"], "refused_recipients": []}


@patch("smtp_modules.client.smtplib.SMTP_SSL")
def test_send_email_ssl_without_auth(mock_smtp_cls, data_storage):
    smtp = mock_smtp_cls.return_value
    smtp.send_message.return_value = {"b@example.com": (550, b"unknown")}
    action = _build_action(data_storage, security="ssl", port=465)

    result = action.run({"to": ["a@example.com", "b@example.com"], "subject": "Alert", "body": "Hello"})

    assert mock_smtp_cls.call_args.args == ("smtp.example.com", 465)
    smtp.starttls.assert_not_called()
    smtp.login.assert_not_called()
    assert result["refused_recipients"] == ["b@example.com"]
    action.log.assert_called_once()


@patch("smtp_modules.client.smtplib.SMTP")
def test_send_email_smtp_error(mock_smtp_cls, data_storage):
    smtp = mock_smtp_cls.return_value
    smtp.login.side_effect = smtplib.SMTPAuthenticationError(535, b"bad credentials")
    action = _build_action(data_storage, username="user", password="wrong")

    assert action.run({"to": ["a@example.com"], "subject": "Alert", "body": "Hello"}) is None
    action.error.assert_called_once()
    smtp.send_message.assert_not_called()


@pytest.mark.parametrize("path", ["../outside.txt", "/etc/passwd", "missing.txt"])
@patch("smtp_modules.client.smtplib.SMTP")
def test_send_email_rejects_attachment_outside_storage(mock_smtp_cls, path, data_storage):
    Path(data_storage).parent.joinpath("outside.txt").touch()
    action = _build_action(data_storage)

    assert action.run({"to": ["a@example.com"], "subject": "Alert", "body": "Hello", "attachments": [path]}) is None
    assert "Attachment not found" in action.error.call_args.args[0]
    mock_smtp_cls.assert_not_called()


@patch("smtp_modules.client.smtplib.SMTP")
def test_send_email_rejects_header_injection(mock_smtp_cls, data_storage):
    action = _build_action(data_storage)

    assert action.run({"to": ["a@example.com"], "subject": "Alert\r\nBcc: x@y", "body": "Hello"}) is None
    action.error.assert_called_once()
    mock_smtp_cls.assert_not_called()


@patch("smtp_modules.client.smtplib.SMTP")
def test_send_email_non_ascii_credentials(mock_smtp_cls, data_storage):
    mock_smtp_cls.return_value.login.side_effect = UnicodeEncodeError("ascii", "pässword", 1, 2, "not ascii")
    action = _build_action(data_storage, username="user", password="pässword")

    assert action.run({"to": ["a@example.com"], "subject": "Alert", "body": "Hello"}) is None
    action.error.assert_called_once()


@patch("smtp_modules.client.smtplib.SMTP")
def test_send_email_message_id_with_display_name_sender(mock_smtp_cls, data_storage):
    mock_smtp_cls.return_value.send_message.return_value = {}
    action = _build_action(data_storage, sender="Alerts <alerts@example.com>")

    result = action.run({"to": ["a@example.com"], "subject": "Alert", "body": "Hello"})

    assert result["message_id"].endswith("@example.com>")
    assert not result["message_id"].endswith(">>")


class NoResolvePath(type(Path())):
    """Mimics S3Path, which has no resolve()."""

    def resolve(self, strict=False):
        raise NotImplementedError


@patch("smtp_modules.client.smtplib.SMTP")
def test_send_email_attachment_on_s3_storage(mock_smtp_cls, data_storage):
    mock_smtp_cls.return_value.send_message.return_value = {}
    Path(data_storage, "report.txt.gz").write_bytes(b"\x1f\x8b")
    action = _build_action(data_storage)
    action._data_path = NoResolvePath(data_storage)

    result = action.run(
        {"to": ["a@example.com"], "subject": "Alert", "body": "Hello", "attachments": ["report.txt.gz"]}
    )

    assert result is not None
    (message,) = mock_smtp_cls.return_value.send_message.call_args.args
    (attachment,) = message.iter_attachments()
    assert attachment.get_content_type() == "application/octet-stream"
    assert attachment.get_content() == b"\x1f\x8b"


@patch("smtp_modules.client.smtplib.SMTP")
def test_send_email_rejects_attachment_traversal_on_s3_storage(mock_smtp_cls, data_storage):
    action = _build_action(data_storage)
    action._data_path = NoResolvePath(data_storage)

    assert action.run({"to": ["a"], "subject": "s", "body": "b", "attachments": ["../outside.txt"]}) is None
    assert "Attachment not found" in action.error.call_args.args[0]


@patch("smtp_modules.client.smtplib.SMTP")
def test_send_email_rejects_symlink_outside_storage(mock_smtp_cls, data_storage):
    outside = Path(data_storage).parent / "secret.txt"
    outside.write_text("secret")
    Path(data_storage, "link.txt").symlink_to(outside)
    action = _build_action(data_storage)

    assert action.run({"to": ["a"], "subject": "s", "body": "b", "attachments": ["link.txt"]}) is None
    assert "Attachment not found" in action.error.call_args.args[0]
    mock_smtp_cls.assert_not_called()


@patch("smtp_modules.client.smtplib.SMTP")
def test_send_email_envelope_uses_bare_addresses(mock_smtp_cls, data_storage):
    smtp = mock_smtp_cls.return_value
    smtp.send_message.return_value = {}
    action = _build_action(data_storage)

    action.run(
        {"to": ["Élodie <elodie@example.com>"], "bcc": ["elodie@example.com"], "subject": "Alert", "body": "Hello"}
    )

    (message,) = smtp.send_message.call_args.args
    assert smtp.send_message.call_args.kwargs["to_addrs"] == ["elodie@example.com"]
    assert message["To"] == "Élodie <elodie@example.com>"


@patch("smtp_modules.client.smtplib.SMTP")
def test_send_email_non_ascii_body_is_7bit_safe(mock_smtp_cls, data_storage):
    smtp = mock_smtp_cls.return_value
    smtp.send_message.return_value = {}
    action = _build_action(data_storage)

    action.run({"to": ["a@example.com"], "subject": "Résumé", "body": "été", "html": "<p>été</p>"})

    (message,) = smtp.send_message.call_args.args
    assert message.as_bytes().isascii()
    assert message.get_body(("plain",)).get_content().strip() == "été"
    assert message.get_body(("html",)).get_content().strip() == "<p>été</p>"
