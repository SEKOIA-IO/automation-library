from azure.identity.aio import ClientSecretCredential  # async credentials only
from msgraph import GraphServiceClient

# Application permissions are requested with the .default scope of Microsoft Graph
GRAPH_DEFAULT_SCOPES = ["https://graph.microsoft.com/.default"]


def create_graph_client(
    tenant_id: str, client_id: str, client_secret: str
) -> tuple[ClientSecretCredential, GraphServiceClient]:
    """
    Create a Microsoft Graph client authenticated as the application (client credentials flow).

    The credential is returned with the client so that the caller can close it
    and release its HTTP transport.
    """
    credentials = ClientSecretCredential(tenant_id=tenant_id, client_id=client_id, client_secret=client_secret)
    client = GraphServiceClient(credentials=credentials, scopes=GRAPH_DEFAULT_SCOPES)

    return credentials, client
