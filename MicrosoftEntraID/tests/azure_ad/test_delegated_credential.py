from unittest.mock import patch

import pytest
from azure.core.exceptions import ClientAuthenticationError

from microsoft_entra_id_modules.azure_ad.delegated_credential import (
    DEFAULT_EXPIRES_IN_SECONDS,
    ConfidentialUsernamePasswordCredential,
    format_authentication_error,
)

SCOPE = "UserAuthenticationMethod.ReadWrite.All"


AADSTS7000218_RESPONSE = {
    "error": "invalid_client",
    "error_description": "AADSTS7000218: The request body must contain the following parameter: "
    "'client_assertion' or 'client_secret'.",
    "error_codes": [7000218],
}


def build_credential() -> ConfidentialUsernamePasswordCredential:
    return ConfidentialUsernamePasswordCredential(
        tenant_id="tenant_id",
        client_id="client_id",
        client_secret="client_secret",
        username="username",
        password="password",
    )


def test_credential_gets_delegated_token_as_confidential_client():
    with patch(
        "microsoft_entra_id_modules.azure_ad.delegated_credential.msal.ConfidentialClientApplication"
    ) as application_class:
        application = application_class.return_value
        application.acquire_token_by_username_password.return_value = {"access_token": "token", "expires_in": 3600}

        credential = build_credential()
        first_token = credential.get_token(SCOPE, claims=None, enable_cae=False)
        second_token = credential.get_token(SCOPE, claims=None, enable_cae=False)

    # The secret is sent to authenticate the app, but the token is obtained with the delegated account (ROPC)
    application_class.assert_called_once_with(
        "client_id",
        client_credential="client_secret",
        authority="https://login.microsoftonline.com/tenant_id",
    )
    application.acquire_token_by_username_password.assert_called_once_with(
        username="username", password="password", scopes=[SCOPE], claims_challenge=None
    )
    application.acquire_token_for_client.assert_not_called()
    assert first_token.token == "token"
    assert second_token is first_token


def test_credential_uses_default_lifetime_when_expires_in_is_missing():
    with (
        patch(
            "microsoft_entra_id_modules.azure_ad.delegated_credential.msal.ConfidentialClientApplication"
        ) as application_class,
        patch("microsoft_entra_id_modules.azure_ad.delegated_credential.time.time", return_value=1000.0),
    ):
        application_class.return_value.acquire_token_by_username_password.return_value = {"access_token": "token"}

        token = build_credential().get_token(SCOPE)

    assert token.token == "token"
    assert token.expires_on == 1000 + DEFAULT_EXPIRES_IN_SECONDS


def test_credential_requests_new_token_on_claims_challenge():
    with patch(
        "microsoft_entra_id_modules.azure_ad.delegated_credential.msal.ConfidentialClientApplication"
    ) as application_class:
        application = application_class.return_value
        application.acquire_token_by_username_password.return_value = {"access_token": "token", "expires_in": 3600}

        credential = build_credential()
        credential.get_token(SCOPE)
        credential.get_token(SCOPE, claims='{"access_token": {}}')

    assert application.acquire_token_by_username_password.call_count == 2


def test_credential_raises_error_with_aadsts_code():
    with patch(
        "microsoft_entra_id_modules.azure_ad.delegated_credential.msal.ConfidentialClientApplication"
    ) as application_class:
        application_class.return_value.acquire_token_by_username_password.return_value = AADSTS7000218_RESPONSE

        with pytest.raises(ClientAuthenticationError, match="AADSTS7000218") as error:
            build_credential().get_token(SCOPE)

    assert "Hint: The application requires a client secret" in error.value.message


@pytest.mark.parametrize(
    "result, expected",
    [
        pytest.param(
            {"error": "invalid_grant", "error_description": "AADSTS50126: bad password", "error_codes": [50126]},
            "invalid_grant: AADSTS50126: bad password Hint: Invalid username or password for the delegated account.",
            id="known-code",
        ),
        pytest.param(
            {"error": "invalid_grant", "error_description": "AADSTS50126: x", "error_codes": [50126, 50076]},
            "invalid_grant: AADSTS50126: x Hint: Invalid username or password for the delegated account. "
            "MFA is required for the delegated account: ROPC does not support MFA.",
            id="several-known-codes",
        ),
        pytest.param(
            {"error": "invalid_request", "error_description": "AADSTS90002: unknown tenant", "error_codes": [90002]},
            "invalid_request: AADSTS90002: unknown tenant",
            id="unknown-code",
        ),
        pytest.param({"error": "server_error", "error_description": "boom"}, "server_error: boom", id="no-codes"),
    ],
)
def test_format_authentication_error(result, expected):
    assert format_authentication_error(result) == expected
