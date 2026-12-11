from unittest.mock import patch

from smtp_modules import SMTPModule
from smtp_modules.account_validator import SMTPAccountValidator
from smtp_modules.models import SMTPModuleConfiguration


def _build_validator() -> SMTPAccountValidator:
    module = SMTPModule()
    module.configuration = SMTPModuleConfiguration(
        host="smtp.example.com", username="user", password="secret", sender="alerts@example.com"
    )
    validator = SMTPAccountValidator(module=module)
    return validator


@patch("smtp_modules.client.smtplib.SMTP")
def test_validate_success(mock_smtp_cls):
    validator = _build_validator()

    assert validator.validate() is True
    mock_smtp_cls.return_value.login.assert_called_once_with("user", "secret")


@patch("smtp_modules.client.smtplib.SMTP")
def test_validate_connection_error(mock_smtp_cls):
    mock_smtp_cls.side_effect = ConnectionRefusedError("refused")
    validator = _build_validator()

    assert validator.validate() is False
    assert validator._error == "Failed to connect to the SMTP server: refused"


@patch("smtp_modules.client.smtplib.SMTP")
def test_validate_non_ascii_credentials(mock_smtp_cls):
    mock_smtp_cls.return_value.login.side_effect = UnicodeEncodeError("ascii", "pässword", 1, 2, "not ascii")
    validator = _build_validator()

    assert validator.validate() is False
    assert validator._error.startswith("Failed to connect to the SMTP server:")


@patch("smtp_modules.client.smtplib.SMTP")
def test_validate_password_without_username(mock_smtp_cls):
    validator = _build_validator()
    validator.module.configuration.username = None

    assert validator.validate() is False
    assert validator._error == "Failed to connect to the SMTP server: Username and password must be set together"
    mock_smtp_cls.assert_not_called()
