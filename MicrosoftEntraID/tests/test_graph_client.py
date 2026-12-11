from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from azure.core.credentials import AccessToken
from azure.identity.aio import ClientSecretCredential
from kiota_authentication_azure.azure_identity_access_token_provider import AzureIdentityAccessTokenProvider
from msgraph import GraphServiceClient

from microsoft_entra_id_modules import graph_client
from microsoft_entra_id_modules.graph_client import GRAPH_DEFAULT_SCOPES, NonClosingCredential, create_graph_client


def test_create_graph_client_authenticates_with_client_secret_and_default_scope():
    with (
        patch.object(graph_client, "ClientSecretCredential") as credential_class,
        patch.object(graph_client, "GraphServiceClient") as client_class,
    ):
        credentials, client = create_graph_client(tenant_id="tenant", client_id="client", client_secret="secret")

    credential_class.assert_called_once_with(tenant_id="tenant", client_id="client", client_secret="secret")
    client_class.assert_called_once()
    assert client_class.call_args.kwargs["scopes"] == GRAPH_DEFAULT_SCOPES
    graph_credential = client_class.call_args.kwargs["credentials"]
    assert isinstance(graph_credential, NonClosingCredential)
    assert graph_credential._credential is credential_class.return_value
    assert credentials is credential_class.return_value
    assert client is client_class.return_value


def test_create_graph_client_returns_real_sdk_objects():
    credentials, client = create_graph_client(
        tenant_id="00000000-0000-0000-0000-000000000000", client_id="client", client_secret="secret"
    )

    assert isinstance(credentials, ClientSecretCredential)
    assert isinstance(client, GraphServiceClient)
    assert GRAPH_DEFAULT_SCOPES == ["https://graph.microsoft.com/.default"]
    # The Graph client gets the proxy, the caller gets the real credential to close it
    token_provider = client.request_adapter._authentication_provider.access_token_provider
    assert isinstance(token_provider._credentials, NonClosingCredential)
    assert token_provider._credentials._credential is credentials


@pytest.fixture
def credential() -> MagicMock:
    credential = MagicMock()
    credential.get_token = AsyncMock(return_value=AccessToken("token", 0))
    credential.get_token_info = AsyncMock(return_value="token_info")
    credential.close = AsyncMock()
    return credential


@pytest.mark.parametrize(
    "method, scopes, kwargs, expected",
    [
        ("get_token", ("scope",), {"enable_cae": True}, AccessToken("token", 0)),
        ("get_token_info", ("scope", "other_scope"), {}, "token_info"),
    ],
)
@pytest.mark.asyncio
async def test_non_closing_credential_delegates_tokens(credential, method, scopes, kwargs, expected):
    assert await getattr(NonClosingCredential(credential), method)(*scopes, **kwargs) == expected
    getattr(credential, method).assert_awaited_once_with(*scopes, **kwargs)


@pytest.mark.asyncio
async def test_non_closing_credential_ignores_close(credential):
    wrapper = NonClosingCredential(credential)

    await wrapper.close()
    async with wrapper as entered:
        assert entered is wrapper

    credential.close.assert_not_awaited()


@pytest.mark.asyncio
async def test_kiota_token_provider_does_not_close_the_graph_credential(credential):
    """
    kiota closes the credential after each token request. Without the proxy, this closes the HTTP transport of
    the credential and the next token refresh fails with "HTTP transport has already been closed".
    """
    provider = AzureIdentityAccessTokenProvider(NonClosingCredential(credential), None, GRAPH_DEFAULT_SCOPES)

    for _ in range(2):
        token = await provider.get_authorization_token("https://graph.microsoft.com/v1.0/auditLogs/signIns")
        assert token == "token"

    assert credential.get_token.await_count == 2
    credential.close.assert_not_awaited()
