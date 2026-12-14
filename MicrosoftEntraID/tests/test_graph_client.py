from unittest.mock import patch

from azure.identity.aio import ClientSecretCredential
from msgraph import GraphServiceClient

from microsoft_entra_id_modules import graph_client
from microsoft_entra_id_modules.graph_client import GRAPH_DEFAULT_SCOPES, create_graph_client


def test_create_graph_client_authenticates_with_client_secret_and_default_scope():
    with (
        patch.object(graph_client, "ClientSecretCredential") as credential_class,
        patch.object(graph_client, "GraphServiceClient") as client_class,
    ):
        credentials, client = create_graph_client(tenant_id="tenant", client_id="client", client_secret="secret")

    credential_class.assert_called_once_with(tenant_id="tenant", client_id="client", client_secret="secret")
    client_class.assert_called_once_with(credentials=credential_class.return_value, scopes=GRAPH_DEFAULT_SCOPES)
    assert credentials is credential_class.return_value
    assert client is client_class.return_value


def test_create_graph_client_returns_real_sdk_objects():
    credentials, client = create_graph_client(tenant_id="tenant", client_id="client", client_secret="secret")

    assert isinstance(credentials, ClientSecretCredential)
    assert isinstance(client, GraphServiceClient)
    assert GRAPH_DEFAULT_SCOPES == ["https://graph.microsoft.com/.default"]
