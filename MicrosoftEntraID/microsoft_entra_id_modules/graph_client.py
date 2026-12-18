from typing import Any

from azure.core.credentials import AccessToken, AccessTokenInfo
from azure.identity.aio import ClientSecretCredential  # async credentials only
from msgraph import GraphServiceClient

# Application permissions are requested with the .default scope of Microsoft Graph
GRAPH_DEFAULT_SCOPES = ["https://graph.microsoft.com/.default"]


class NonClosingCredential:
    """
    Async credential proxy whose close() does nothing.

    kiota's AzureIdentityAccessTokenProvider closes the credential after every token request, which
    closes its HTTP transport. azure-core refuses to reopen a closed transport, so once the cached
    token expires the next request fails with "HTTP transport has already been closed".
    The wrapped credential is closed by the owner of the Graph client instead.
    """

    def __init__(self, credential: ClientSecretCredential) -> None:
        self._credential = credential

    async def get_token(self, *scopes: str, **kwargs: Any) -> AccessToken:
        return await self._credential.get_token(*scopes, **kwargs)

    async def get_token_info(self, *scopes: str, **kwargs: Any) -> AccessTokenInfo:
        return await self._credential.get_token_info(*scopes, **kwargs)

    async def close(self) -> None:
        pass

    async def __aenter__(self) -> NonClosingCredential:
        return self

    async def __aexit__(self, *args: Any) -> None:
        pass


def create_graph_client(
    tenant_id: str, client_id: str, client_secret: str
) -> tuple[ClientSecretCredential, GraphServiceClient]:
    """
    Create a Microsoft Graph client authenticated as the application (client credentials flow).

    The credential is returned with the client so that the caller can close it
    and release its HTTP transport: the Graph client never closes it (see NonClosingCredential).
    """
    credentials = ClientSecretCredential(tenant_id=tenant_id, client_id=client_id, client_secret=client_secret)
    client = GraphServiceClient(credentials=NonClosingCredential(credentials), scopes=GRAPH_DEFAULT_SCOPES)

    return credentials, client
