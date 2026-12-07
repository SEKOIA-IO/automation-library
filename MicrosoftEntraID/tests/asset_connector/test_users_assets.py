import datetime
import json
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
import requests_mock
from kiota_abstractions.api_error import APIError
from msgraph.generated.models.user import User
from sekoia_automation.module import Module

from azure_ad.asset_connector.user_assets import EntraIDAssetConnector, EntraIDAssetConnectorConfiguration


@pytest.fixture
def test_entra_id_asset_connector(symphony_storage):
    module = Module()
    module_configuration: dict = {
        "tenant_id": "fake_tenant_id",
        "client_id": "fake_client_id",
        "client_secret": "fake_client_secret",
    }
    module.configuration = module_configuration

    test_entra_id_asset_connector = EntraIDAssetConnector(module=module, data_path=symphony_storage)
    test_entra_id_asset_connector.configuration = {
        "sekoia_base_url": "https://sekoia.io",
        "sekoia_api_key": "fake_api_key",
        "frequency": 60,
    }

    test_entra_id_asset_connector.log = Mock()
    test_entra_id_asset_connector.log_exception = Mock()

    yield test_entra_id_asset_connector


def mock_graph_service_client():
    """
    Returns a mock GraphServiceClient with users.get() async method returning a mock response.
    """
    mock_client = MagicMock()
    return mock_client


async def empty_async_generator(*args, **kwargs):
    for item in ():
        yield item


def make_graph_user(user_id: str, created_date_time: datetime.datetime) -> User:
    """A Graph user as the users list returns it."""
    return User(id=user_id, user_principal_name=f"{user_id}@example.com", created_date_time=created_date_time)


def mock_graph_service_client_for_users(mock_client, mock_user_list):
    """
    Returns a mock GraphServiceClient with users.get() async method returning a mock response with .value = mock_user_list and .odata_next_link = None.
    """
    mock_users = MagicMock()
    mock_users.get = AsyncMock(return_value=MagicMock(value=mock_user_list, odata_next_link=None))
    mock_client.users = mock_users
    return mock_client


def mock_graph_service_client_by_user_id(mock_client, mock_user):
    """
    Returns a mock GraphServiceClient with users.by_user_id() async method returning a mock response with .value = mock_user and .odata_next_link = None.
    """
    mock_by_user_id = MagicMock()
    mock_by_user_id.get = AsyncMock(return_value=mock_user)
    mock_users = MagicMock()
    mock_users.by_user_id.return_value = mock_by_user_id
    mock_client.users = mock_users
    return mock_client


def mock_graph_service_client_for_groups(mock_client, mock_group_list):
    """
    Returns a mock GraphServiceClient with users.by_user_id().member_of.get() async method
    returning a mock response with .value = mock_group_list and .odata_next_link = None.
    """
    mock_member_of = MagicMock()
    mock_member_of.get = AsyncMock(return_value=MagicMock(value=mock_group_list, odata_next_link=None))
    mock_by_user_id = MagicMock()
    mock_by_user_id.member_of = mock_member_of
    mock_users = MagicMock()
    mock_users.by_user_id.return_value = mock_by_user_id
    mock_client.users = mock_users
    return mock_client


def test_configuration(test_entra_id_asset_connector):
    assert test_entra_id_asset_connector.module.configuration["tenant_id"] == "fake_tenant_id"
    assert test_entra_id_asset_connector.module.configuration["client_id"] == "fake_client_id"
    assert test_entra_id_asset_connector.module.configuration["client_secret"] == "fake_client_secret"


def test_map_fields(test_entra_id_asset_connector):
    # Mocking the UserOCSFModel and UserOCSF for testing
    from msgraph.generated.models.user import User
    from sekoia_automation.asset_connector.models.ocsf.user import Group as UserOCSFGroup

    # Mocking the user and groups
    asset_user = User(
        user_principal_name="testuser@example.com",
        id="user_id",
        display_name="Test User",
        mail="testuser@example.com",
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.timezone.utc),
        account_enabled=True,
        department="Engineering",
        job_title="Software Engineer",
        employee_id="EMP123",
        employee_type="Employee",
        company_name="Acme Corp",
        office_location="New York",
    )
    has_mfa = True
    asset_groups = []
    is_admin = False
    result = test_entra_id_asset_connector.map_fields(asset_user, has_mfa, asset_groups, is_admin)
    assert result.user.name == "testuser@example.com"
    assert result.user.uid == "user_id"
    assert result.user.has_mfa == has_mfa
    assert result.user.display_name == "Test User"
    assert result.user.domain == "example.com"
    assert result.user.type_id == 1  # UserTypeId.USER
    assert result.user.type == "User"
    # Verify org field is populated
    assert result.user.org is not None
    assert result.user.org.name == "Acme Corp"
    assert result.user.org.ou_name == "New York"
    # Verify enrichments are created
    assert result.enrichments is not None
    assert len(result.enrichments) > 0
    # Verify account enrichment
    account_enrichment = next((e for e in result.enrichments if e.name == "account"), None)
    assert account_enrichment is not None
    assert account_enrichment.data.is_enabled is True


def test_map_fields_without_org(test_entra_id_asset_connector):
    """Test mapping when organization fields are not available."""
    from msgraph.generated.models.user import User
    from sekoia_automation.asset_connector.models.ocsf.user import Group as UserOCSFGroup

    # Mocking the user without company name or office location
    asset_user = User(
        user_principal_name="testuser@example.com",
        id="user_id",
        display_name="Test User",
        mail="testuser@example.com",
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.timezone.utc),
        account_enabled=True,
    )
    has_mfa = False
    asset_groups = []
    is_admin = False
    result = test_entra_id_asset_connector.map_fields(asset_user, has_mfa, asset_groups, is_admin)
    assert result.user.name == "testuser@example.com"
    assert result.user.uid == "user_id"
    # Verify org field is None when company_name is not provided
    assert result.user.org is None


def test_map_fields_with_admin_user_type(test_entra_id_asset_connector):
    """Test that user type is correctly set to Admin when is_admin=True."""
    from msgraph.generated.models.user import User
    from sekoia_automation.asset_connector.models.ocsf.user import UserTypeId, UserTypeStr

    asset_user = User(
        user_principal_name="admin@example.com",
        id="admin_user_id",
        display_name="Admin User",
        mail="admin@example.com",
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.timezone.utc),
        account_enabled=True,
    )
    has_mfa = True
    asset_groups = []
    is_admin = True

    result = test_entra_id_asset_connector.map_fields(asset_user, has_mfa, asset_groups, is_admin)

    assert result.user.name == "admin@example.com"
    assert result.user.uid == "admin_user_id"
    assert result.user.type_id == UserTypeId.ADMIN
    assert result.user.type == UserTypeStr.ADMIN


@pytest.mark.asyncio
async def test_fetch_user_groups(test_entra_id_asset_connector):
    # Arrange
    user_id = "test-user-id"
    mock_group = MagicMock()
    mock_group.display_name = "Test Group"
    mock_group.id = "group-id"
    from msgraph.generated.models.group import Group

    mock_group.__class__ = Group
    mock_client = mock_graph_service_client()
    # Patch the client to return the mock response
    test_entra_id_asset_connector._client = mock_graph_service_client_for_groups(mock_client, [mock_group])

    # Act
    groups = await test_entra_id_asset_connector.fetch_user_groups(user_id)

    # Assert
    assert len(groups) == 1
    assert groups[0].name == "Test Group"
    assert groups[0].uid == "group-id"


@pytest.mark.asyncio
async def test_fetch_user_mfa(test_entra_id_asset_connector):
    user_id = "test-user-id"
    test_entra_id_asset_connector.client = mock_graph_service_client()

    # Mock authentication methods
    from msgraph.generated.models.microsoft_authenticator_authentication_method import (
        MicrosoftAuthenticatorAuthenticationMethod,
    )
    from msgraph.generated.models.phone_authentication_method import PhoneAuthenticationMethod
    from msgraph.generated.models.software_oath_authentication_method import SoftwareOathAuthenticationMethod

    # Case 1: User has Microsoft Authenticator (should return True)
    mock_method = MicrosoftAuthenticatorAuthenticationMethod()
    mock_response = MagicMock()
    mock_response.value = [mock_method]
    test_entra_id_asset_connector.client.users.by_user_id.return_value.authentication.methods.get = AsyncMock(
        return_value=mock_response
    )
    has_mfa = await test_entra_id_asset_connector.fetch_user_mfa(user_id)
    assert has_mfa is True

    # Case 2: User has Software OATH (should return True)
    mock_method = SoftwareOathAuthenticationMethod()
    mock_response.value = [mock_method]
    test_entra_id_asset_connector.client.users.by_user_id.return_value.authentication.methods.get = AsyncMock(
        return_value=mock_response
    )
    has_mfa = await test_entra_id_asset_connector.fetch_user_mfa(user_id)
    assert has_mfa is True

    # Case 3: User has Phone Authentication (should return True)
    mock_method = PhoneAuthenticationMethod()
    mock_response.value = [mock_method]
    test_entra_id_asset_connector.client.users.by_user_id.return_value.authentication.methods.get = AsyncMock(
        return_value=mock_response
    )
    has_mfa = await test_entra_id_asset_connector.fetch_user_mfa(user_id)
    assert has_mfa is True

    # Case 4: User has no MFA methods (should return False)
    mock_response.value = []
    test_entra_id_asset_connector.client.users.by_user_id.return_value.authentication.methods.get = AsyncMock(
        return_value=mock_response
    )
    has_mfa = await test_entra_id_asset_connector.fetch_user_mfa(user_id)
    assert has_mfa is False


@pytest.mark.asyncio
async def test_fetch_new_users(test_entra_id_asset_connector):
    # Arrange
    from msgraph.generated.models.user import User

    # Create mock users returned by Graph API
    mock_user1 = User(
        id="user1",
        user_principal_name="user1@example.com",
        display_name="User One",
        mail="user1@example.com",
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.timezone.utc),
    )
    mock_user2 = User(
        id="user2",
        user_principal_name="user2@example.com",
        display_name="User Two",
        mail="user2@example.com",
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.timezone.utc),
    )
    mock_users_response = MagicMock()
    mock_users_response.value = [mock_user1, mock_user2]
    mock_users_response.odata_next_link = None
    test_entra_id_asset_connector.client = mock_graph_service_client()

    # Patch the GraphServiceClient to return the mock users
    test_entra_id_asset_connector.client.users.get = AsyncMock(return_value=mock_users_response)

    # Patch fetch_user to avoid calling real sub-methods
    mock_user_ocsf_model = MagicMock()
    mock_user_ocsf_model.time = datetime.datetime.now().timestamp()
    test_entra_id_asset_connector.fetch_user = AsyncMock(return_value=mock_user_ocsf_model)

    # Act
    result = [user async for user in test_entra_id_asset_connector.fetch_new_users()]

    # Assert
    assert len(result) == 2
    test_entra_id_asset_connector.client.users.get.assert_awaited_once()
    assert test_entra_id_asset_connector.fetch_user.await_count == 2
    assert all(user is mock_user_ocsf_model for user in result)


@pytest.mark.asyncio
async def test_fetch_new_users_with_pagination(test_entra_id_asset_connector):
    from msgraph.generated.models.user import User

    test_entra_id_asset_connector.client = mock_graph_service_client()

    # First page of users
    mock_user1 = User(
        id="user1", user_principal_name="user1@example.com", display_name="User One", mail="user1@example.com"
    )
    mock_users_response_1 = MagicMock()
    mock_users_response_1.value = [mock_user1]
    mock_users_response_1.odata_next_link = "next-page-link"

    # Second page of users
    mock_user2 = User(
        id="user2", user_principal_name="user2@example.com", display_name="User Two", mail="user2@example.com"
    )
    mock_users_response_2 = MagicMock()
    mock_users_response_2.value = [mock_user2]
    mock_users_response_2.odata_next_link = None

    # Patch the GraphServiceClient to return the mock users for each page
    test_entra_id_asset_connector.client = MagicMock()
    test_entra_id_asset_connector.client.users.get = AsyncMock(return_value=mock_users_response_1)
    test_entra_id_asset_connector.client.users.with_url.return_value.get = AsyncMock(
        return_value=mock_users_response_2
    )

    # Patch fetch_user to avoid calling real sub-methods
    mock_user_ocsf_model_1 = MagicMock()
    mock_user_ocsf_model_1.time = datetime.datetime.now().timestamp()
    mock_user_ocsf_model_2 = MagicMock()
    mock_user_ocsf_model_2.time = datetime.datetime.now().timestamp()
    # Side effect for fetch_user: first call returns model 1, second call returns model 2
    test_entra_id_asset_connector.fetch_user = AsyncMock(side_effect=[mock_user_ocsf_model_1, mock_user_ocsf_model_2])

    # Act
    result = [user async for user in test_entra_id_asset_connector.fetch_new_users()]

    # Assert
    assert len(result) == 2
    test_entra_id_asset_connector.client.users.get.assert_awaited_once()
    test_entra_id_asset_connector.client.users.with_url.return_value.get.assert_awaited_once()
    assert test_entra_id_asset_connector.fetch_user.await_count == 2
    assert result[0] is mock_user_ocsf_model_1
    assert result[1] is mock_user_ocsf_model_2


@pytest.mark.asyncio
async def test_update_checkpoint(test_entra_id_asset_connector):
    """Test that update_checkpoint saves the exact creation date and the users seen at it."""
    # Arrange
    test_entra_id_asset_connector.record_new_user(
        make_graph_user("user1", datetime.datetime(2022, 1, 1, tzinfo=datetime.timezone.utc))
    )

    # Act
    await test_entra_id_asset_connector.update_checkpoint()

    # Assert
    assert test_entra_id_asset_connector.most_recent_date_seen == "2022-01-01T00:00:00+00:00"
    assert test_entra_id_asset_connector.most_recent_date_seen_ids == ["user1"]


@pytest.mark.asyncio
async def test_update_checkpoint_keeps_every_user_of_the_last_date(test_entra_id_asset_connector):
    """Test that users sharing the checkpoint date are all recorded, and older ones dropped."""
    # Arrange
    same_date = datetime.datetime(2023, 1, 1, tzinfo=datetime.timezone.utc)
    test_entra_id_asset_connector.record_new_user(
        make_graph_user("older", datetime.datetime(2022, 1, 1, tzinfo=datetime.timezone.utc))
    )
    test_entra_id_asset_connector.record_new_user(make_graph_user("user1", same_date))
    test_entra_id_asset_connector.record_new_user(make_graph_user("user2", same_date))

    # Act
    await test_entra_id_asset_connector.update_checkpoint()

    # Assert
    assert test_entra_id_asset_connector.most_recent_date_seen == "2023-01-01T00:00:00+00:00"
    assert test_entra_id_asset_connector.most_recent_date_seen_ids == ["user1", "user2"]


@pytest.mark.asyncio
async def test_update_checkpoint_with_nothing_collected(test_entra_id_asset_connector):
    """Test that update_checkpoint returns early when nothing was collected."""
    # Arrange
    test_entra_id_asset_connector._latest_date = None

    # Act
    await test_entra_id_asset_connector.update_checkpoint()

    # Assert
    most_recent_date = test_entra_id_asset_connector.most_recent_date_seen
    assert most_recent_date is None


@pytest.mark.asyncio
async def test_close_client_with_credentials(test_entra_id_asset_connector):
    """Test that close_client closes credentials and clears client when credentials exist."""
    # Arrange
    mock_credentials = AsyncMock()
    test_entra_id_asset_connector._credentials = mock_credentials
    test_entra_id_asset_connector._client = MagicMock()

    # Act
    await test_entra_id_asset_connector.close_client()

    # Assert
    mock_credentials.close.assert_awaited_once()
    assert test_entra_id_asset_connector._credentials is None
    assert test_entra_id_asset_connector._client is None


@pytest.mark.asyncio
async def test_close_client_without_credentials(test_entra_id_asset_connector):
    """Test that close_client works correctly when credentials are not set."""
    # Arrange
    test_entra_id_asset_connector._credentials = None
    test_entra_id_asset_connector._client = MagicMock()

    # Act
    await test_entra_id_asset_connector.close_client()

    # Assert
    assert test_entra_id_asset_connector._credentials is None
    assert test_entra_id_asset_connector._client is None


@pytest.mark.asyncio
async def test_fetch_user_admin_roles_returns_true(test_entra_id_asset_connector):
    """Test that fetch_user_admin_roles returns True when user has admin roles."""
    # Arrange
    user_id = "test-user-id"
    mock_role = MagicMock()
    mock_roles_response = MagicMock()
    mock_roles_response.value = [mock_role]
    mock_client = mock_graph_service_client()
    mock_client.users.by_user_id.return_value.transitive_member_of.graph_directory_role.get = AsyncMock(
        return_value=mock_roles_response
    )
    test_entra_id_asset_connector._client = mock_client

    # Act
    is_admin = await test_entra_id_asset_connector.fetch_user_admin_roles(user_id)

    # Assert
    assert is_admin is True


@pytest.mark.asyncio
async def test_fetch_user_admin_roles_returns_false(test_entra_id_asset_connector):
    """Test that fetch_user_admin_roles returns False when user has no admin roles."""
    # Arrange
    user_id = "test-user-id"
    mock_roles_response = MagicMock()
    mock_roles_response.value = []
    mock_client = mock_graph_service_client()
    mock_client.users.by_user_id.return_value.transitive_member_of.graph_directory_role.get = AsyncMock(
        return_value=mock_roles_response
    )
    test_entra_id_asset_connector._client = mock_client

    # Act
    is_admin = await test_entra_id_asset_connector.fetch_user_admin_roles(user_id)

    # Assert
    assert is_admin is False


@pytest.mark.asyncio
async def test_fetch_user_admin_roles_error_handling(test_entra_id_asset_connector):
    """Test that fetch_user_admin_roles raises ValueError when API call fails."""
    # Arrange
    user_id = "test-user-id"
    mock_client = mock_graph_service_client()
    mock_client.users.by_user_id.return_value.transitive_member_of.graph_directory_role.get = AsyncMock(
        side_effect=Exception("API Error")
    )
    test_entra_id_asset_connector._client = mock_client

    # Act & Assert
    with pytest.raises(ValueError, match="Error fetching user admin roles"):
        await test_entra_id_asset_connector.fetch_user_admin_roles(user_id)


@pytest.mark.asyncio
async def test_fetch_user_with_user_id(test_entra_id_asset_connector):
    """Test that fetch_user calls all sub-methods when user.id is set."""
    from msgraph.generated.models.user import User

    # Arrange
    mock_user = User(id="user-id", user_principal_name="user@example.com")
    test_entra_id_asset_connector.fetch_user_mfa = AsyncMock(return_value=True)
    test_entra_id_asset_connector.fetch_user_groups = AsyncMock(return_value=[])
    test_entra_id_asset_connector.fetch_user_admin_roles = AsyncMock(return_value=False)
    test_entra_id_asset_connector.map_fields = MagicMock(return_value=MagicMock())

    # Act
    await test_entra_id_asset_connector.fetch_user(mock_user)

    # Assert
    test_entra_id_asset_connector.fetch_user_mfa.assert_awaited_once_with("user-id")
    test_entra_id_asset_connector.fetch_user_groups.assert_awaited_once_with("user-id")
    test_entra_id_asset_connector.fetch_user_admin_roles.assert_awaited_once_with("user-id")
    test_entra_id_asset_connector.map_fields.assert_called_once_with(mock_user, True, [], False)


@pytest.mark.asyncio
async def test_fetch_user_without_user_id(test_entra_id_asset_connector):
    """Test that fetch_user skips sub-methods when user.id is None."""
    from msgraph.generated.models.user import User

    # Arrange
    mock_user = User(id=None, user_principal_name="user@example.com")
    test_entra_id_asset_connector.fetch_user_mfa = AsyncMock(return_value=True)
    test_entra_id_asset_connector.fetch_user_groups = AsyncMock(return_value=[])
    test_entra_id_asset_connector.fetch_user_admin_roles = AsyncMock(return_value=False)
    test_entra_id_asset_connector.map_fields = MagicMock(return_value=MagicMock())

    # Act
    await test_entra_id_asset_connector.fetch_user(mock_user)

    # Assert: no sub-methods should be called when id is None
    test_entra_id_asset_connector.fetch_user_mfa.assert_not_called()
    test_entra_id_asset_connector.fetch_user_groups.assert_not_called()
    test_entra_id_asset_connector.fetch_user_admin_roles.assert_not_called()
    test_entra_id_asset_connector.map_fields.assert_called_once_with(mock_user, False, [], False)


@pytest.mark.asyncio
async def test_fetch_user_groups_empty_response(test_entra_id_asset_connector):
    """Test that fetch_user_groups returns empty list when API response has no groups."""
    # Arrange
    user_id = "test-user-id"
    mock_response = MagicMock()
    mock_response.value = []
    mock_response.odata_next_link = None
    mock_client = mock_graph_service_client()
    mock_client.users.by_user_id.return_value.member_of.get = AsyncMock(return_value=mock_response)
    test_entra_id_asset_connector._client = mock_client

    # Act
    groups = await test_entra_id_asset_connector.fetch_user_groups(user_id)

    # Assert
    assert groups == []


@pytest.mark.asyncio
async def test_fetch_user_groups_filters_non_group_items(test_entra_id_asset_connector):
    """Test that fetch_user_groups filters out non-Group items from the response."""
    from msgraph.generated.models.group import Group

    user_id = "test-user-id"
    mock_group = MagicMock()
    mock_group.__class__ = Group
    mock_group.display_name = "Real Group"
    mock_group.id = "group-id"

    non_group_item = MagicMock()  # Not a Group instance

    mock_response = MagicMock()
    mock_response.value = [mock_group, non_group_item]
    mock_response.odata_next_link = None
    mock_client = mock_graph_service_client()
    mock_client.users.by_user_id.return_value.member_of.get = AsyncMock(return_value=mock_response)
    test_entra_id_asset_connector._client = mock_client

    # Act
    groups = await test_entra_id_asset_connector.fetch_user_groups(user_id)

    # Assert: only the real Group should be returned
    assert len(groups) == 1
    assert groups[0].name == "Real Group"


@pytest.mark.asyncio
async def test_fetch_user_mfa_none_response(test_entra_id_asset_connector):
    """Test that fetch_user_mfa returns False when API returns None."""
    # Arrange
    user_id = "test-user-id"
    mock_client = mock_graph_service_client()
    mock_client.users.by_user_id.return_value.authentication.methods.get = AsyncMock(return_value=None)
    test_entra_id_asset_connector._client = mock_client

    # Act
    has_mfa = await test_entra_id_asset_connector.fetch_user_mfa(user_id)

    # Assert
    assert has_mfa is False


@pytest.mark.asyncio
async def test_fetch_new_users_empty_response(test_entra_id_asset_connector):
    """Test that fetch_new_users yields nothing when API returns empty users list."""
    # Arrange
    mock_users_response = MagicMock()
    mock_users_response.value = []
    mock_users_response.odata_next_link = None
    test_entra_id_asset_connector.client = mock_graph_service_client()
    test_entra_id_asset_connector.client.users.get = AsyncMock(return_value=mock_users_response)

    # Act
    result = [user async for user in test_entra_id_asset_connector.fetch_new_users()]

    # Assert
    assert result == []


@pytest.mark.asyncio
async def test_fetch_new_users_with_last_run_date(test_entra_id_asset_connector):
    """Test that fetch_new_users passes last_run_date as filter parameter."""
    from msgraph.generated.models.user import User

    last_run_date = "2025-01-01T00:00:00+00:00"
    mock_user = User(
        id="user1",
        user_principal_name="user1@example.com",
        display_name="User One",
        mail="user1@example.com",
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.timezone.utc),
    )
    mock_users_response = MagicMock()
    mock_users_response.value = [mock_user]
    mock_users_response.odata_next_link = None
    test_entra_id_asset_connector.client = mock_graph_service_client()
    test_entra_id_asset_connector.client.users.get = AsyncMock(return_value=mock_users_response)

    mock_user_ocsf_model = MagicMock()
    mock_user_ocsf_model.time = datetime.datetime.now().timestamp()
    test_entra_id_asset_connector.fetch_user = AsyncMock(return_value=mock_user_ocsf_model)

    # Act
    result = [user async for user in test_entra_id_asset_connector.fetch_new_users(last_run_date=last_run_date)]

    # Assert
    assert len(result) == 1
    call_kwargs = test_entra_id_asset_connector.client.users.get.call_args
    config = call_kwargs.kwargs["request_configuration"]
    assert config.query_parameters.filter == f"createdDateTime ge {last_run_date}"


@pytest.mark.asyncio
async def test_get_assets_calls_close_client_on_error(test_entra_id_asset_connector):
    """Test that get_assets always calls close_client even when fetch_new_users raises."""

    # Arrange
    async def mock_fetch_new_users_error(last_run_date=None):
        raise ValueError("Fetch error")
        yield  # make it an async generator

    test_entra_id_asset_connector.fetch_new_users = mock_fetch_new_users_error
    test_entra_id_asset_connector.close_client = AsyncMock()

    # Act & Assert
    with pytest.raises(ValueError, match="Fetch error"):
        async for _ in test_entra_id_asset_connector.get_assets():
            pass

    test_entra_id_asset_connector.close_client.assert_awaited_once()


@pytest.mark.asyncio
async def test_fetch_user_groups_error_handling(test_entra_id_asset_connector):
    """Test that fetch_user_groups raises ValueError when API call fails."""
    # Arrange
    user_id = "test-user-id"
    mock_client = mock_graph_service_client()
    mock_client.users.by_user_id.return_value.member_of.get = AsyncMock(side_effect=Exception("API Error"))
    test_entra_id_asset_connector._client = mock_client

    # Act & Assert
    with pytest.raises(ValueError, match="Error fetching user groups"):
        await test_entra_id_asset_connector.fetch_user_groups(user_id)


@pytest.mark.asyncio
async def test_fetch_user_mfa_error_handling(test_entra_id_asset_connector):
    """Test that fetch_user_mfa raises ValueError when API call fails."""
    # Arrange
    user_id = "test-user-id"
    mock_client = mock_graph_service_client()
    mock_client.users.by_user_id.return_value.authentication.methods.get = AsyncMock(
        side_effect=Exception("API Error")
    )
    test_entra_id_asset_connector._client = mock_client

    # Act & Assert
    with pytest.raises(ValueError, match="Error fetching user MFA"):
        await test_entra_id_asset_connector.fetch_user_mfa(user_id)


@pytest.mark.asyncio
async def test_fetch_new_users_error_handling(test_entra_id_asset_connector):
    """Test that fetch_new_users raises ValueError when API call fails."""
    # Arrange
    mock_client = mock_graph_service_client()
    mock_client.users.get = AsyncMock(side_effect=Exception("API Error"))
    test_entra_id_asset_connector._client = mock_client

    # Act & Assert
    with pytest.raises(ValueError, match="Error fetching users"):
        async for _ in test_entra_id_asset_connector.fetch_new_users():
            pass


@pytest.mark.asyncio
async def test_fetch_user_groups_with_pagination(test_entra_id_asset_connector):
    """Test that fetch_user_groups handles pagination correctly."""
    # Arrange
    from msgraph.generated.models.group import Group

    user_id = "test-user-id"
    mock_group1 = MagicMock()
    mock_group1.display_name = "Group 1"
    mock_group1.id = "group-1"
    mock_group1.__class__ = Group

    mock_group2 = MagicMock()
    mock_group2.display_name = "Group 2"
    mock_group2.id = "group-2"
    mock_group2.__class__ = Group

    # First page response
    mock_response1 = MagicMock()
    mock_response1.value = [mock_group1]
    mock_response1.odata_next_link = "next-page-link"

    # Second page response
    mock_response2 = MagicMock()
    mock_response2.value = [mock_group2]
    mock_response2.odata_next_link = None

    mock_client = mock_graph_service_client()
    mock_member_of = MagicMock()
    mock_member_of.get = AsyncMock(side_effect=[mock_response1, mock_response2])
    mock_by_user_id = MagicMock()
    mock_by_user_id.member_of = mock_member_of
    mock_by_user_id.member_of.with_url.return_value.get = AsyncMock(return_value=mock_response2)
    mock_users = MagicMock()
    mock_users.by_user_id.return_value = mock_by_user_id
    mock_client.users = mock_users
    test_entra_id_asset_connector._client = mock_client

    # Act
    groups = await test_entra_id_asset_connector.fetch_user_groups(user_id)

    # Assert
    assert len(groups) == 2
    assert groups[0].name == "Group 1"
    assert groups[0].uid == "group-1"
    assert groups[1].name == "Group 2"
    assert groups[1].uid == "group-2"


@pytest.mark.asyncio
async def test_get_assets(test_entra_id_asset_connector):
    """Test that get_assets yields UserOCSFModel objects."""
    # Arrange
    mock_user_ocsf_model = MagicMock()
    mock_user_ocsf_model.time = datetime.datetime.now().timestamp()

    async def mock_fetch_new_users(last_run_date=None):
        yield mock_user_ocsf_model

    test_entra_id_asset_connector.fetch_new_users = mock_fetch_new_users
    test_entra_id_asset_connector.fetch_refreshed_users = empty_async_generator

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.get_assets()]

    # Assert
    assert len(assets) == 1
    assert assets[0] is mock_user_ocsf_model


@pytest.mark.asyncio
async def test_get_assets_with_last_run_date(test_entra_id_asset_connector):
    """Test that get_assets uses most_recent_date_seen when available."""
    # Arrange
    with test_entra_id_asset_connector.context as cache:
        cache["most_recent_date_seen"] = "2022-01-01T00:00:00+00:00"

    mock_user_ocsf_model = MagicMock()
    mock_user_ocsf_model.time = datetime.datetime.now().timestamp()

    # Track calls to fetch_new_users
    call_tracker = {"last_run_date": None}

    async def mock_fetch_new_users(last_run_date=None):
        call_tracker["last_run_date"] = last_run_date
        yield mock_user_ocsf_model

    test_entra_id_asset_connector.fetch_new_users = mock_fetch_new_users
    test_entra_id_asset_connector.fetch_refreshed_users = empty_async_generator

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.get_assets()]

    # Assert
    assert len(assets) == 1
    # Verify that the last_run_date was passed
    assert call_tracker["last_run_date"] == "2022-01-01T00:00:00+00:00"


def test_map_fields_with_none_values(test_entra_id_asset_connector):
    """Test that map_fields handles None values correctly."""
    from msgraph.generated.models.user import User
    from sekoia_automation.asset_connector.models.ocsf.user import Group as UserOCSFGroup

    # Create user with None values (but keep id as a string since it's required)
    asset_user = User(
        user_principal_name=None,
        id="test-id",  # Keep this as a string since uid is required
        display_name=None,
        mail=None,
        created_date_time=None,
    )
    has_mfa = False
    asset_groups = []

    # Act
    result = test_entra_id_asset_connector.map_fields(asset_user, has_mfa, asset_groups, False)

    # Assert
    assert result.user.name == "Unknown"
    assert result.user.uid == "test-id"
    assert result.user.has_mfa is False
    assert result.user.full_name == "Unknown"
    assert result.user.email_addr is None
    assert result.user.account.uid is None
    assert result.time == 0  # Should be 0 when created_date_time is None


def test_map_fields_with_groups(test_entra_id_asset_connector):
    """Test that map_fields correctly handles user groups."""
    from msgraph.generated.models.user import User
    from sekoia_automation.asset_connector.models.ocsf.user import Group as UserOCSFGroup

    # Create user
    asset_user = User(
        user_principal_name="testuser@example.com",
        id="user_id",
        display_name="Test User",
        mail="testuser@example.com",
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.timezone.utc),
    )
    has_mfa = True
    asset_groups = [
        UserOCSFGroup(name="Group 1", uid="group-1"),
        UserOCSFGroup(name="Group 2", uid="group-2"),
    ]

    # Act
    result = test_entra_id_asset_connector.map_fields(asset_user, has_mfa, asset_groups, False)

    # Assert
    assert result.user.groups is not None
    assert len(result.user.groups) == 2
    assert result.user.groups[0].name == "Group 1"
    assert result.user.groups[1].name == "Group 2"


def test_map_fields_domain_extraction(test_entra_id_asset_connector):
    """Test that domain is correctly extracted from userPrincipalName."""
    from msgraph.generated.models.user import User

    # Create user with domain
    asset_user = User(
        user_principal_name="testuser@example.com",
        id="user_id",
        display_name="Test User",
        mail="testuser@example.com",
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.timezone.utc),
    )

    result = test_entra_id_asset_connector.map_fields(asset_user, False, [], False)

    assert result.user.domain == "example.com"


def test_map_fields_domain_extraction_no_domain(test_entra_id_asset_connector):
    """Test that domain is None when userPrincipalName has no @ sign."""
    from msgraph.generated.models.user import User

    # Create user without @ in userPrincipalName
    asset_user = User(
        user_principal_name="testuser",
        id="user_id",
        display_name="Test User",
        mail="testuser@example.com",
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.timezone.utc),
    )

    result = test_entra_id_asset_connector.map_fields(asset_user, False, [], False)

    assert result.user.domain is None


def test_map_fields_user_type_detection_admin(test_entra_id_asset_connector):
    """Test that user type is correctly set to Admin based on employee_type."""
    from msgraph.generated.models.user import User
    from sekoia_automation.asset_connector.models.ocsf.user import UserTypeId, UserTypeStr

    asset_user = User(
        user_principal_name="admin@example.com",
        id="user_id",
        display_name="Admin User",
        mail="admin@example.com",
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.timezone.utc),
        employee_type="Administrator",
    )

    result = test_entra_id_asset_connector.map_fields(asset_user, False, [], True)

    assert result.user.type_id == UserTypeId.ADMIN
    assert result.user.type == UserTypeStr.ADMIN


def test_map_fields_user_type_detection_service(test_entra_id_asset_connector):
    """Test that user type is correctly set to Service based on employee_type."""
    from msgraph.generated.models.user import User
    from sekoia_automation.asset_connector.models.ocsf.user import UserTypeId, UserTypeStr

    asset_user = User(
        user_principal_name="service@example.com",
        id="user_id",
        display_name="Service Account",
        mail="service@example.com",
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.timezone.utc),
        employee_type="Service Account",
    )

    result = test_entra_id_asset_connector.map_fields(asset_user, False, [], False)

    assert result.user.type_id == UserTypeId.USER
    assert result.user.type == UserTypeStr.USER


def test_map_fields_enrichment_with_sign_in_activity(test_entra_id_asset_connector):
    """Test that enrichments include last_logon when sign_in_activity is present."""
    from msgraph.generated.models.sign_in_activity import SignInActivity
    from msgraph.generated.models.user import User

    sign_in_activity = SignInActivity()
    sign_in_activity.last_sign_in_date_time = datetime.datetime(2025, 12, 1, 10, 0, 0, tzinfo=datetime.timezone.utc)

    asset_user = User(
        user_principal_name="testuser@example.com",
        id="user_id",
        display_name="Test User",
        mail="testuser@example.com",
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.timezone.utc),
        account_enabled=True,
        sign_in_activity=sign_in_activity,
    )

    result = test_entra_id_asset_connector.map_fields(asset_user, False, [], False)

    assert result.enrichments is not None
    account_enrichment = next((e for e in result.enrichments if e.name == "account"), None)
    assert account_enrichment is not None
    assert account_enrichment.data.last_logon is not None
    assert "2025-12-01" in account_enrichment.data.last_logon


def test_map_fields_enrichment_with_employment_info(test_entra_id_asset_connector):
    """Test that enrichments include employment info when available."""
    from msgraph.generated.models.user import User

    asset_user = User(
        user_principal_name="testuser@example.com",
        id="user_id",
        display_name="Test User",
        mail="testuser@example.com",
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.timezone.utc),
        department="Engineering",
        job_title="Senior Engineer",
        employee_id="EMP123",
        employee_type="Full-Time",
    )

    result = test_entra_id_asset_connector.map_fields(asset_user, False, [], False)

    assert result.enrichments is not None
    employment_enrichment = next((e for e in result.enrichments if e.name == "employment"), None)
    assert employment_enrichment is not None
    assert "Engineering" in employment_enrichment.value or "Senior Engineer" in employment_enrichment.value


def test_map_fields_enrichment_without_optional_fields(test_entra_id_asset_connector):
    """Test that enrichments are created with minimal data."""
    from msgraph.generated.models.user import User

    asset_user = User(
        user_principal_name="testuser@example.com",
        id="user_id",
        display_name="Test User",
        mail="testuser@example.com",
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.timezone.utc),
    )

    result = test_entra_id_asset_connector.map_fields(asset_user, False, [], False)

    # Account enrichment should always be present
    assert result.enrichments is not None
    account_enrichment = next((e for e in result.enrichments if e.name == "account"), None)
    assert account_enrichment is not None
    # Employment enrichment should not be present when no employment data is available
    employment_enrichment = next((e for e in result.enrichments if e.name == "employment"), None)
    assert employment_enrichment is None


@pytest.mark.asyncio
async def test_reset_checkpoint(test_entra_id_asset_connector):
    """Test that reset_checkpoint clears both the creation date and the refresh cursor."""
    # Arrange: set a checkpoint first
    test_entra_id_asset_connector.record_new_user(
        make_graph_user("user1", datetime.datetime(2022, 1, 1, tzinfo=datetime.timezone.utc))
    )
    test_entra_id_asset_connector._pending_refresh_cursor = "2021-01-01T00:00:00+00:00"
    await test_entra_id_asset_connector.update_checkpoint()
    assert test_entra_id_asset_connector.most_recent_date_seen is not None

    # Act
    await test_entra_id_asset_connector.reset_checkpoint()

    # Assert
    assert test_entra_id_asset_connector.most_recent_date_seen is None
    assert test_entra_id_asset_connector.most_recent_date_seen_ids == []
    assert test_entra_id_asset_connector.refresh_cursor_date is None
    assert test_entra_id_asset_connector._latest_date is None


@pytest.mark.asyncio
async def test_reset_checkpoint_when_no_checkpoint_set(test_entra_id_asset_connector):
    """Test that reset_checkpoint is a no-op when no checkpoint has been saved."""
    # Arrange: ensure no checkpoint is set
    assert test_entra_id_asset_connector.most_recent_date_seen is None

    # Act — should not raise
    await test_entra_id_asset_connector.reset_checkpoint()

    # Assert
    assert test_entra_id_asset_connector.most_recent_date_seen is None
    assert test_entra_id_asset_connector._latest_date is None


def test_get_mapped_fields(test_entra_id_asset_connector):
    expected = {
        "id": "user.uid",
        "display_name": "user.full_name",
        "mail": "user.email_addr",
        "user_principal_name": "user.name",
        "company_name": "user.org.name",
        "office_location": "user.org.ou_name",
        "on_premises_sam_account_name": "user.uid_alt",
        "on_premises_security_identifier": "user.account.uid",
        "security_identifier": "user.account.uid",
        "account_enabled": "enrichments.account.data.is_enabled",
        "department": "enrichments.employment.value",
        "job_title": "enrichments.employment.value",
        "sign_in_activity.last_sign_in_date_time": "enrichments.account.data.last_logon",
        "last_password_change_date_time": "enrichments.account.data.last_time_password_change",
        "created_date_time": "time",
    }

    assert test_entra_id_asset_connector.get_mapped_fields() == expected


def test_get_mapped_fields_failed(test_entra_id_asset_connector):
    not_expected = {
        "id": "user.uid",
        "display_name": "user.full_name",
    }

    assert test_entra_id_asset_connector.get_mapped_fields() != not_expected


def mock_list_users(users, captured=None, undated_users=()):
    """Replaces EntraIDAssetConnector.list_users with a fixed listing, agnostic to the date filters."""

    async def _list_users(user_filter, limit=None):
        if user_filter == "createdDateTime eq null":
            for user in undated_users:
                yield user
            return
        if captured is not None:
            captured["filter"] = user_filter
            captured["limit"] = limit
        for user in users if limit is None else users[:limit]:
            yield user

    return _list_users


async def mock_fetch_user(user):
    asset = MagicMock()
    asset.user.uid = user.id
    return asset


def uids(assets):
    return [asset.user.uid for asset in assets]


def configure_refresh(connector, refresh_users_per_cycle):
    connector.configuration = {
        "sekoia_base_url": "https://sekoia.io",
        "sekoia_api_key": "fake_api_key",
        "frequency": 60,
        "refresh_users_per_cycle": refresh_users_per_cycle,
    }


def test_batch_push_interval_defaults_to_10_when_the_configuration_lacks_it(test_entra_id_asset_connector):
    """A configuration saved before the field existed does not hold it: the connector default applies."""
    configure_refresh(test_entra_id_asset_connector, 1000)

    assert "batch_push_interval" not in test_entra_id_asset_connector.configuration.model_fields_set
    assert test_entra_id_asset_connector.batch_push_interval == 10.0


def test_batch_push_interval_default_matches_the_descriptor():
    descriptor = json.loads((Path(__file__).parents[2] / "connector_entra_id_user_assets.json").read_text())

    field = descriptor["arguments"]["properties"]["batch_push_interval"]
    assert field["default"] == EntraIDAssetConnectorConfiguration.model_fields["batch_push_interval"].default
    assert "batch_push_interval" in descriptor["arguments"]["internal"]


@pytest.mark.asyncio
async def test_batch_push_interval_is_read_from_the_configuration(test_entra_id_asset_connector):
    """The value set on the platform reaches the SDK property that paces the batch pushes."""
    # Arrange
    test_entra_id_asset_connector.configuration = {
        "sekoia_base_url": "https://sekoia.io",
        "sekoia_api_key": "fake_api_key",
        "batch_push_interval": 5,
    }
    test_entra_id_asset_connector._stop_event = Mock()

    # Act
    await test_entra_id_asset_connector._pause_between_batches()

    # Assert
    assert test_entra_id_asset_connector.batch_push_interval == 5.0
    test_entra_id_asset_connector._stop_event.wait.assert_called_once_with(5.0)


def test_refresh_users_per_cycle_defaults_to_1000(test_entra_id_asset_connector):
    assert test_entra_id_asset_connector.configuration.refresh_users_per_cycle == 1000


@pytest.mark.asyncio
async def test_get_assets_collects_users_created_in_the_checkpoint_second(test_entra_id_asset_connector):
    """A user created in the same second as the last one collected must not be skipped."""
    # Arrange
    checkpoint = datetime.datetime(2024, 5, 6, 12, 0, 0, tzinfo=datetime.timezone.utc)
    with test_entra_id_asset_connector.context as cache:
        cache["most_recent_date_seen"] = checkpoint.isoformat()
        cache["most_recent_date_seen_ids"] = ["already_collected"]

    captured: dict = {}
    test_entra_id_asset_connector.list_users = mock_list_users(
        [make_graph_user("already_collected", checkpoint), make_graph_user("same_second", checkpoint)],
        captured,
    )
    test_entra_id_asset_connector.fetch_user = mock_fetch_user
    test_entra_id_asset_connector.fetch_refreshed_users = empty_async_generator

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.get_assets()]
    await test_entra_id_asset_connector.update_checkpoint()

    # Assert
    assert captured["filter"] == f"createdDateTime ge {checkpoint.isoformat()}"
    assert uids(assets) == ["same_second"]
    assert test_entra_id_asset_connector.most_recent_date_seen == checkpoint.isoformat()
    assert test_entra_id_asset_connector.most_recent_date_seen_ids == ["already_collected", "same_second"]


@pytest.mark.asyncio
async def test_fetch_refreshed_users_queries_a_slice_from_the_cursor(test_entra_id_asset_connector):
    """The refresh walk asks Graph for one slice, oldest first, from the stored cursor."""
    # Arrange
    cursor = "2024-01-01T00:00:00+00:00"
    with test_entra_id_asset_connector.context as cache:
        cache["refresh_cursor_date"] = cursor
    configure_refresh(test_entra_id_asset_connector, 2)

    captured: dict = {}

    async def users_get(request_configuration=None):
        captured["params"] = request_configuration.query_parameters
        return MagicMock(
            value=[make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.timezone.utc))],
            odata_next_link=None,
        )

    mock_client = mock_graph_service_client()
    mock_users = MagicMock()
    mock_users.get = users_get
    mock_client.users = mock_users
    test_entra_id_asset_connector._client = mock_client
    test_entra_id_asset_connector.fetch_user = mock_fetch_user

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.fetch_refreshed_users(set())]

    # Assert
    assert uids(assets) == ["user1"]
    assert captured["params"].filter == f"createdDateTime ge {cursor}"
    assert captured["params"].orderby == ["createdDateTime asc"]
    assert captured["params"].top == 2
    assert captured["params"].select == EntraIDAssetConnector.USER_SELECT_FIELDS


@pytest.mark.asyncio
async def test_fetch_refreshed_users_advances_the_cursor(test_entra_id_asset_connector):
    """A full slice moves the cursor to the creation date of its last user."""
    # Arrange
    configure_refresh(test_entra_id_asset_connector, 2)
    last_date = datetime.datetime(2024, 3, 1, tzinfo=datetime.timezone.utc)
    test_entra_id_asset_connector.list_users = mock_list_users(
        [
            make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.timezone.utc)),
            make_graph_user("user2", last_date),
        ]
    )
    test_entra_id_asset_connector.fetch_user = mock_fetch_user

    # Act
    pending = []
    async for asset in test_entra_id_asset_connector.fetch_refreshed_users(set()):
        pending.append(test_entra_id_asset_connector._pending_refresh_cursor)

    # Assert: the cursor is set before the last user is yielded, so the batch holding it
    # commits the cursor even when the refreshed users exactly fill it
    assert pending == ["2024-02-01T00:00:00+00:00", last_date.isoformat()]
    assert test_entra_id_asset_connector.refresh_cursor_date is None

    await test_entra_id_asset_connector.update_checkpoint()
    assert test_entra_id_asset_connector.refresh_cursor_date == last_date.isoformat()


@pytest.mark.asyncio
async def test_fetch_refreshed_users_restarts_at_the_end_of_the_inventory(test_entra_id_asset_connector):
    """A slice shorter than asked means the walk reached the end: start over next cycle."""
    # Arrange
    configure_refresh(test_entra_id_asset_connector, 5)
    with test_entra_id_asset_connector.context as cache:
        cache["refresh_cursor_date"] = "2024-01-01T00:00:00+00:00"
    test_entra_id_asset_connector.list_users = mock_list_users(
        [make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.timezone.utc))]
    )
    test_entra_id_asset_connector.fetch_user = mock_fetch_user

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.fetch_refreshed_users(set())]
    await test_entra_id_asset_connector.update_checkpoint()

    # Assert
    assert uids(assets) == ["user1"]
    assert test_entra_id_asset_connector.refresh_cursor_date is None


@pytest.mark.asyncio
async def test_fetch_refreshed_users_skips_users_already_sent(test_entra_id_asset_connector):
    """Users collected as new in the same run are not refreshed on top of it."""
    # Arrange
    configure_refresh(test_entra_id_asset_connector, 2)
    test_entra_id_asset_connector.list_users = mock_list_users(
        [
            make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.timezone.utc)),
            make_graph_user("user2", datetime.datetime(2024, 3, 1, tzinfo=datetime.timezone.utc)),
        ]
    )
    test_entra_id_asset_connector.fetch_user = mock_fetch_user

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.fetch_refreshed_users({"user1"})]
    await test_entra_id_asset_connector.update_checkpoint()

    # Assert
    assert uids(assets) == ["user2"]
    assert test_entra_id_asset_connector.refresh_cursor_date == "2024-03-01T00:00:00+00:00"


@pytest.mark.asyncio
async def test_fetch_refreshed_users_saves_the_cursor_when_nothing_is_refreshed(test_entra_id_asset_connector):
    """A slice entirely made of users already sent still moves the walk forward."""
    # Arrange
    configure_refresh(test_entra_id_asset_connector, 1)
    test_entra_id_asset_connector.list_users = mock_list_users(
        [make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.timezone.utc))]
    )
    test_entra_id_asset_connector.fetch_user = mock_fetch_user

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.fetch_refreshed_users({"user1"})]

    # Assert: saved right away, no asset is pushed for this slice
    assert assets == []
    assert test_entra_id_asset_connector.refresh_cursor_date == "2024-02-01T00:00:00+00:00"


@pytest.mark.asyncio
async def test_fetch_refreshed_users_skips_a_creation_date_larger_than_a_slice(test_entra_id_asset_connector):
    """More users sharing a creation date than a slice holds must not stall the walk."""
    # Arrange
    configure_refresh(test_entra_id_asset_connector, 2)
    shared_date = datetime.datetime(2024, 2, 1, tzinfo=datetime.timezone.utc)
    with test_entra_id_asset_connector.context as cache:
        cache["refresh_cursor_date"] = shared_date.isoformat()
    test_entra_id_asset_connector.list_users = mock_list_users(
        [make_graph_user("user1", shared_date), make_graph_user("user2", shared_date)]
    )
    test_entra_id_asset_connector.fetch_user = mock_fetch_user

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.fetch_refreshed_users(set())]
    await test_entra_id_asset_connector.update_checkpoint()

    # Assert
    assert uids(assets) == ["user1", "user2"]
    assert test_entra_id_asset_connector.refresh_cursor_date == "2024-02-01T00:00:01+00:00"
    assert test_entra_id_asset_connector.log.call_args.kwargs["level"] == "warning"


@pytest.mark.asyncio
async def test_fetch_refreshed_users_disabled(test_entra_id_asset_connector):
    """A slice size of 0 turns the refresh off without querying Graph."""
    # Arrange
    configure_refresh(test_entra_id_asset_connector, 0)

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.fetch_refreshed_users(set())]

    # Assert
    assert assets == []
    assert test_entra_id_asset_connector.refresh_cursor_date is None


@pytest.mark.asyncio
async def test_fetch_refreshed_users_error_handling(test_entra_id_asset_connector):
    # Arrange
    configure_refresh(test_entra_id_asset_connector, 2)

    async def failing_list_users(user_filter, limit=None):
        raise Exception("API Error")
        yield

    test_entra_id_asset_connector.list_users = failing_list_users

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.fetch_refreshed_users(set())]

    # Assert: the refresh stops, the cycle goes on
    assert assets == []
    assert test_entra_id_asset_connector.refresh_cursor_date is None
    logged = [call.kwargs["message"] for call in test_entra_id_asset_connector.log.call_args_list]
    assert "Error fetching users to refresh: API Error" in logged


@pytest.mark.asyncio
async def test_get_assets_refreshes_existing_users_after_the_new_ones(test_entra_id_asset_connector):
    """New users first, then the refresh slice, which excludes what was just sent."""
    # Arrange
    new_user = MagicMock()
    new_user.user.uid = "user1"
    excluded: dict = {}

    async def mock_fetch_new_users(last_run_date=None):
        yield new_user

    async def mock_fetch_refreshed_users(excluded_user_ids):
        excluded["ids"] = set(excluded_user_ids)
        yield "refreshed"

    test_entra_id_asset_connector.fetch_new_users = mock_fetch_new_users
    test_entra_id_asset_connector.fetch_refreshed_users = mock_fetch_refreshed_users

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.get_assets()]

    # Assert
    assert assets == [new_user, "refreshed"]
    assert excluded["ids"] == {"user1"}


@pytest.mark.asyncio
async def test_list_users_stops_at_the_limit_across_pages(test_entra_id_asset_connector):
    """Pagination is followed until the limit is reached, not until the pages run out."""
    # Arrange
    date = datetime.datetime(2024, 2, 1, tzinfo=datetime.timezone.utc)
    first_page = MagicMock(value=[make_graph_user("user1", date)], odata_next_link="https://next")
    second_page = MagicMock(value=[make_graph_user("user2", date), make_graph_user("user3", date)])
    second_page.odata_next_link = None

    mock_client = mock_graph_service_client()
    mock_users = MagicMock()
    mock_users.get = AsyncMock(return_value=first_page)
    mock_users.with_url.return_value.get = AsyncMock(return_value=second_page)
    mock_client.users = mock_users
    test_entra_id_asset_connector._client = mock_client

    # Act
    users = [user async for user in test_entra_id_asset_connector.list_users(None, limit=2)]

    # Assert
    assert [user.id for user in users] == ["user1", "user2"]
    mock_users.with_url.assert_called_once_with("https://next")


def failing_fetch_user_for(*failing_ids, status=403):
    """fetch_user raising for the given user ids the way fetch_user_mfa wraps a Graph error."""

    async def _fetch_user(user):
        if user.id in failing_ids:
            try:
                raise APIError(message="Graph error", response_status_code=status)
            except APIError as e:
                raise ValueError(f"Error fetching user MFA: {e}") from e
        return await mock_fetch_user(user)

    return _fetch_user


@pytest.mark.asyncio
async def test_fetch_refreshed_users_waits_a_frequency_before_starting_a_new_walk(test_entra_id_asset_connector):
    """A walk completed less than `frequency` ago is not restarted, so the cycle yields nothing."""
    # Arrange
    configure_refresh(test_entra_id_asset_connector, 2)
    with test_entra_id_asset_connector.context as cache:
        cache["last_refresh_completed_at"] = time.time()
    test_entra_id_asset_connector.list_users = Mock(side_effect=AssertionError("Graph must not be queried"))

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.fetch_refreshed_users(set())]

    # Assert
    assert assets == []


@pytest.mark.asyncio
async def test_fetch_refreshed_users_continues_a_walk_in_progress(test_entra_id_asset_connector):
    """A walk in progress goes on whatever the time of the last completed walk."""
    # Arrange
    configure_refresh(test_entra_id_asset_connector, 2)
    with test_entra_id_asset_connector.context as cache:
        cache["last_refresh_completed_at"] = time.time()
        cache["refresh_cursor_date"] = "2024-01-01T00:00:00+00:00"
    test_entra_id_asset_connector.list_users = mock_list_users(
        [make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.timezone.utc))]
    )
    test_entra_id_asset_connector.fetch_user = mock_fetch_user

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.fetch_refreshed_users(set())]

    # Assert
    assert uids(assets) == ["user1"]


@pytest.mark.asyncio
async def test_fetch_refreshed_users_records_the_end_of_the_walk(test_entra_id_asset_connector):
    """Reaching the end of the inventory stores the completion time once the push succeeds."""
    # Arrange
    configure_refresh(test_entra_id_asset_connector, 5)
    test_entra_id_asset_connector.list_users = mock_list_users(
        [make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.timezone.utc))]
    )
    test_entra_id_asset_connector.fetch_user = mock_fetch_user
    before = time.time()

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.fetch_refreshed_users(set())]

    # Assert: not saved before the push
    assert uids(assets) == ["user1"]
    assert test_entra_id_asset_connector.last_refresh_completed_at == 0.0

    await test_entra_id_asset_connector.update_checkpoint()
    assert test_entra_id_asset_connector.last_refresh_completed_at >= before
    assert test_entra_id_asset_connector.refresh_cursor_date is None


@pytest.mark.asyncio
async def test_fetch_refreshed_users_lists_users_without_creation_date_at_the_start_of_a_walk(
    test_entra_id_asset_connector,
):
    """Users without creation date get their own pass; the dated walk never sees them."""
    # Arrange
    configure_refresh(test_entra_id_asset_connector, 2)
    captured: dict = {}
    test_entra_id_asset_connector.list_users = mock_list_users(
        [
            make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.timezone.utc)),
            make_graph_user("user2", datetime.datetime(2024, 3, 1, tzinfo=datetime.timezone.utc)),
        ],
        captured,
        undated_users=[make_graph_user("undated", None)],
    )
    test_entra_id_asset_connector.fetch_user = mock_fetch_user

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.fetch_refreshed_users(set())]
    await test_entra_id_asset_connector.update_checkpoint()

    # Assert
    assert uids(assets) == ["undated", "user1", "user2"]
    assert captured["filter"] == f"createdDateTime ge {EntraIDAssetConnector.REFRESH_WALK_START}"
    assert test_entra_id_asset_connector.refresh_cursor_date == "2024-03-01T00:00:00+00:00"


@pytest.mark.asyncio
async def test_fetch_refreshed_users_skips_users_without_creation_date_mid_walk(test_entra_id_asset_connector):
    """The pass on users without creation date runs once per walk, not on every slice."""
    # Arrange
    configure_refresh(test_entra_id_asset_connector, 2)
    with test_entra_id_asset_connector.context as cache:
        cache["refresh_cursor_date"] = "2024-01-01T00:00:00+00:00"
    test_entra_id_asset_connector.list_users = mock_list_users(
        [make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.timezone.utc))],
        undated_users=[make_graph_user("undated", None)],
    )
    test_entra_id_asset_connector.fetch_user = mock_fetch_user

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.fetch_refreshed_users(set())]

    # Assert
    assert uids(assets) == ["user1"]


@pytest.mark.asyncio
async def test_fetch_refreshed_users_skips_a_user_that_cannot_be_read(test_entra_id_asset_connector):
    """A failing user is logged and skipped; the walk still moves past it."""
    # Arrange
    configure_refresh(test_entra_id_asset_connector, 3)
    last_date = datetime.datetime(2024, 4, 1, tzinfo=datetime.timezone.utc)
    test_entra_id_asset_connector.list_users = mock_list_users(
        [
            make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.timezone.utc)),
            make_graph_user("restricted", datetime.datetime(2024, 3, 1, tzinfo=datetime.timezone.utc)),
            make_graph_user("deleted", last_date),
        ]
    )
    test_entra_id_asset_connector.fetch_user = failing_fetch_user_for("restricted", "deleted")

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.fetch_refreshed_users(set())]
    await test_entra_id_asset_connector.update_checkpoint()

    # Assert: the end-of-slice cursor rides with the last asset actually yielded
    assert uids(assets) == ["user1"]
    assert test_entra_id_asset_connector.refresh_cursor_date == last_date.isoformat()
    logged = [call.kwargs["message"] for call in test_entra_id_asset_connector.log.call_args_list]
    assert any("restricted" in message for message in logged)
    assert any("deleted" in message for message in logged)


@pytest.mark.asyncio
async def test_fetch_refreshed_users_saves_the_cursor_when_every_user_fails(test_entra_id_asset_connector):
    """A slice where no user can be read pushes nothing, so its cursor is saved right away."""
    # Arrange
    configure_refresh(test_entra_id_asset_connector, 1)
    test_entra_id_asset_connector.list_users = mock_list_users(
        [make_graph_user("restricted", datetime.datetime(2024, 2, 1, tzinfo=datetime.timezone.utc))]
    )
    test_entra_id_asset_connector.fetch_user = failing_fetch_user_for("restricted")

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.fetch_refreshed_users(set())]

    # Assert
    assert assets == []
    assert test_entra_id_asset_connector.refresh_cursor_date == "2024-02-01T00:00:00+00:00"


@pytest.mark.asyncio
async def test_fetch_new_users_skips_a_user_that_cannot_be_read(test_entra_id_asset_connector):
    """A failing new user is skipped but the checkpoint still moves past it."""
    # Arrange
    restricted_date = datetime.datetime(2024, 3, 1, tzinfo=datetime.timezone.utc)
    test_entra_id_asset_connector.list_users = mock_list_users(
        [
            make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.timezone.utc)),
            make_graph_user("restricted", restricted_date),
        ]
    )
    test_entra_id_asset_connector.fetch_user = failing_fetch_user_for("restricted")

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.fetch_new_users()]
    await test_entra_id_asset_connector.update_checkpoint()

    # Assert
    assert uids(assets) == ["user1"]
    assert test_entra_id_asset_connector.most_recent_date_seen == restricted_date.isoformat()
    assert test_entra_id_asset_connector.most_recent_date_seen_ids == ["restricted"]


@pytest.mark.asyncio
async def test_get_assets_drops_the_refresh_progress_of_a_failed_push(test_entra_id_asset_connector):
    """A push that failed without raising leaves pending progress: it must not be saved by the next push."""
    # Arrange
    test_entra_id_asset_connector._pending_refresh_cursor = "2030-01-01T00:00:00+00:00"
    test_entra_id_asset_connector._pending_refresh_completed_at = time.time()
    test_entra_id_asset_connector.fetch_new_users = empty_async_generator
    test_entra_id_asset_connector.fetch_refreshed_users = empty_async_generator

    # Act
    [asset async for asset in test_entra_id_asset_connector.get_assets()]
    await test_entra_id_asset_connector.update_checkpoint()

    # Assert
    assert test_entra_id_asset_connector.refresh_cursor_date is None
    assert test_entra_id_asset_connector.last_refresh_completed_at == 0.0


@pytest.mark.asyncio
async def test_asset_fetch_cycle_sleeps_once_the_walk_is_complete(test_entra_id_asset_connector, monkeypatch):
    """Cycles run back to back while a walk is in progress, then the connector sleeps."""
    # Arrange
    connector = test_entra_id_asset_connector
    configure_refresh(connector, 2)
    dates = [datetime.datetime(2024, month, 1, tzinfo=datetime.timezone.utc) for month in (1, 2, 3)]
    tenant = [make_graph_user(f"user{index}", date) for index, date in enumerate(dates, start=1)]
    with connector.context as cache:
        cache["most_recent_date_seen"] = dates[-1].isoformat()
        cache["most_recent_date_seen_ids"] = ["user3"]

    async def list_users(user_filter, limit=None):
        if user_filter == "createdDateTime eq null":
            return
        since = datetime.datetime.fromisoformat(user_filter.removeprefix("createdDateTime ge "))
        for user in [user for user in tenant if user.created_date_time >= since][:limit]:
            yield user

    async def fetch_user(user):
        return connector.map_fields(user, False, [], False)

    async def successful_push(batch):
        await connector.update_checkpoint()

    connector.list_users = list_users
    connector.fetch_user = fetch_user
    connector.push_assets_to_sekoia = AsyncMock(side_effect=successful_push)
    connector.close_client = AsyncMock()
    sleep = AsyncMock()
    monkeypatch.setattr("sekoia_automation.asset_connector.async_connector.asyncio.sleep", sleep)

    # Act / Assert: user1-user2, then user2-user3, then user3 alone ends the walk
    for _ in range(3):
        await connector.asset_fetch_cycle()
        sleep.assert_not_awaited()

    await connector.asset_fetch_cycle()
    sleep.assert_awaited_once()
    assert connector.push_assets_to_sekoia.await_count == 3


@pytest.mark.asyncio
async def test_fetch_user_or_skip_raises_on_errors_not_about_the_user(test_entra_id_asset_connector):
    """Only 403 and 404 skip a user: an outage or throttling must not move the checkpoints."""
    # Arrange
    user = make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.timezone.utc))
    test_entra_id_asset_connector.fetch_user = failing_fetch_user_for("user1", status=503)

    # Act / Assert
    with pytest.raises(ValueError, match="Error fetching user MFA"):
        await test_entra_id_asset_connector.fetch_user_or_skip(user)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [403, 404])
async def test_fetch_user_or_skip_skips_users_graph_refuses(test_entra_id_asset_connector, status):
    # Arrange
    user = make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.timezone.utc))
    test_entra_id_asset_connector.fetch_user = failing_fetch_user_for("user1", status=status)

    # Act / Assert
    assert await test_entra_id_asset_connector.fetch_user_or_skip(user) is None


@pytest.mark.asyncio
async def test_fetch_refreshed_users_stops_before_a_user_failing_on_an_outage(test_entra_id_asset_connector):
    """An outage stops the walk at the failing user: the cursor does not move past it."""
    # Arrange
    configure_refresh(test_entra_id_asset_connector, 3)
    test_entra_id_asset_connector.list_users = mock_list_users(
        [
            make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.timezone.utc)),
            make_graph_user("user2", datetime.datetime(2024, 3, 1, tzinfo=datetime.timezone.utc)),
            make_graph_user("user3", datetime.datetime(2024, 4, 1, tzinfo=datetime.timezone.utc)),
        ]
    )
    test_entra_id_asset_connector.fetch_user = failing_fetch_user_for("user2", status=503)

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.fetch_refreshed_users(set())]
    await test_entra_id_asset_connector.update_checkpoint()

    # Assert
    assert uids(assets) == ["user1"]
    assert test_entra_id_asset_connector.refresh_cursor_date == "2024-02-01T00:00:00+00:00"
    assert test_entra_id_asset_connector.last_refresh_completed_at == 0.0


@pytest.mark.asyncio
async def test_fetch_refreshed_users_walks_on_when_users_without_creation_date_cannot_be_listed(
    test_entra_id_asset_connector,
):
    """A rejected `createdDateTime eq null` query must not hold back the dated walk."""
    # Arrange
    configure_refresh(test_entra_id_asset_connector, 2)
    dated = mock_list_users([make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.timezone.utc))])

    async def list_users(user_filter, limit=None):
        if user_filter == "createdDateTime eq null":
            raise Exception("Unsupported query")
        async for user in dated(user_filter, limit):
            yield user

    test_entra_id_asset_connector.list_users = list_users
    test_entra_id_asset_connector.fetch_user = mock_fetch_user

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.fetch_refreshed_users(set())]

    # Assert
    assert uids(assets) == ["user1"]
    assert test_entra_id_asset_connector.log.call_args_list[0].kwargs["level"] == "warning"


@pytest.mark.asyncio
async def test_get_assets_keeps_the_new_users_when_the_refresh_listing_fails(test_entra_id_asset_connector):
    """A refresh listing error stops the refresh only, not the cycle."""
    # Arrange
    configure_refresh(test_entra_id_asset_connector, 2)
    new_user = make_graph_user("new", datetime.datetime(2024, 5, 1, tzinfo=datetime.timezone.utc))

    async def list_users(user_filter, limit=None):
        if user_filter is None:
            yield new_user
            return
        raise Exception("Graph outage")

    test_entra_id_asset_connector.list_users = list_users
    test_entra_id_asset_connector.fetch_user = mock_fetch_user
    test_entra_id_asset_connector.close_client = AsyncMock()

    # Act
    assets = [asset async for asset in test_entra_id_asset_connector.get_assets()]

    # Assert
    assert uids(assets) == ["new"]


@pytest.mark.asyncio
async def test_get_assets_holds_the_walk_back_after_a_failed_push(test_entra_id_asset_connector):
    """Progress left pending means its push failed: the walk sits the next cycle out."""
    # Arrange
    test_entra_id_asset_connector._pending_refresh_cursor = "2024-02-01T00:00:00+00:00"
    test_entra_id_asset_connector.fetch_new_users = empty_async_generator
    refreshed = AsyncMock()

    async def fetch_refreshed_users(excluded_user_ids):
        await refreshed()
        return
        yield

    test_entra_id_asset_connector.fetch_refreshed_users = fetch_refreshed_users
    test_entra_id_asset_connector.close_client = AsyncMock()

    # Act / Assert: the held-back cycle yields nothing, so the SDK sleeps
    assert [asset async for asset in test_entra_id_asset_connector.get_assets()] == []
    refreshed.assert_not_awaited()

    # Act / Assert: the following cycle resumes the walk
    [asset async for asset in test_entra_id_asset_connector.get_assets()]
    refreshed.assert_awaited_once()


ON_PREMISES_SID = "S-1-5-21-1500703765-3354019915-535386580-1662"
CLOUD_SID = "S-1-12-1-1234567890-1098765432-2345678901-3456789012"


@pytest.mark.parametrize(
    ("on_premises_sid", "cloud_sid", "expected"),
    [
        (ON_PREMISES_SID, CLOUD_SID, ON_PREMISES_SID),
        (ON_PREMISES_SID.lower(), None, ON_PREMISES_SID),
        (None, CLOUD_SID, CLOUD_SID),
        ("S-1-5-21-1500703765-3354019915-535386580-500", CLOUD_SID, CLOUD_SID),
        ("Unknown", "0b6f5a3e-8e2c-4b1a-9d1f-2a3b4c5d6e7f", None),
        (None, None, None),
    ],
)
def test_map_fields_sends_the_account_sid(test_entra_id_asset_connector, on_premises_sid, cloud_sid, expected):
    from msgraph.generated.models.user import User

    asset_user = User(
        id="user-id",
        user_principal_name="jdoe@corp.example",
        mail="jdoe@corp.example",
        on_premises_security_identifier=on_premises_sid,
        security_identifier=cloud_sid,
    )

    result = test_entra_id_asset_connector.map_fields(asset_user, False, [], False)

    assert result.user.account.uid == expected
    assert result.user.uid == "user-id"


def graph_client_denying(*fields, status=403):
    """Graph client reading every user, but answering `status` on the given fields: mfa, groups, admin_roles."""
    client = MagicMock()
    by_user_id = client.users.by_user_id.return_value
    by_user_id.member_of.get = AsyncMock(return_value=MagicMock(value=[], odata_next_link=None))
    by_user_id.transitive_member_of.graph_directory_role.get = AsyncMock(return_value=MagicMock(value=[]))
    by_user_id.authentication.methods.get = AsyncMock(return_value=MagicMock(value=[]))
    endpoints = {
        "mfa": by_user_id.authentication.methods,
        "groups": by_user_id.member_of,
        "admin_roles": by_user_id.transitive_member_of.graph_directory_role,
    }
    for field in fields:
        endpoints[field].get = AsyncMock(side_effect=APIError(message="accessDenied", response_status_code=status))
    return client


def unreadable_field_warnings(connector, field):
    return [
        call
        for call in connector.log.call_args_list
        if call.kwargs.get("level") == "warning" and f"without their {field}:" in call.kwargs["message"]
    ]


@pytest.mark.asyncio
async def test_get_assets_collects_the_users_without_mfa_when_graph_denies_it(test_entra_id_asset_connector):
    """A configuration forced without UserAuthenticationMethod.Read.All pushes every user, MFA left out,
    with one warning per cycle naming the permission."""
    # Arrange
    configure_refresh(test_entra_id_asset_connector, 0)
    created = datetime.datetime(2024, 1, 1, tzinfo=datetime.timezone.utc)
    users = [make_graph_user("user1", created), make_graph_user("user2", created)]
    test_entra_id_asset_connector.list_users = mock_list_users(users)

    for cycle in (1, 2):
        # close_client drops the client at the end of each cycle
        test_entra_id_asset_connector._client = graph_client_denying("mfa")

        # Act
        assets = [asset async for asset in test_entra_id_asset_connector.get_assets()]

        # Assert
        assert uids(assets) == ["user1", "user2"]
        assert all(asset.user.has_mfa is None for asset in assets)
        assert "has_mfa" not in assets[0].model_dump(exclude_none=True)["user"]
        warnings = unreadable_field_warnings(test_entra_id_asset_connector, "MFA status")
        assert len(warnings) == cycle
        assert "UserAuthenticationMethod.Read.All" in warnings[-1].kwargs["message"]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [403, 404])
async def test_fetch_user_sends_the_user_without_the_fields_graph_refuses(test_entra_id_asset_connector, status):
    """Groups and admin roles Graph refuses to read are left out, the user is still sent, one warning per field."""
    # Arrange
    test_entra_id_asset_connector._client = graph_client_denying("groups", "admin_roles", status=status)
    created = datetime.datetime(2024, 1, 1, tzinfo=datetime.timezone.utc)

    # Act
    assets = [
        await test_entra_id_asset_connector.fetch_user_or_skip(make_graph_user(user_id, created))
        for user_id in ("user1", "user2")
    ]

    # Assert
    assert uids(assets) == ["user1", "user2"]
    user = assets[0].model_dump(exclude_none=True)["user"]
    assert "groups" not in user
    assert "type_id" not in user
    assert "type" not in user
    assert user["has_mfa"] is False
    for field in ("groups", "admin roles"):
        warnings = unreadable_field_warnings(test_entra_id_asset_connector, field)
        assert len(warnings) == 1
        assert "Directory.Read.All" in warnings[0].kwargs["message"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field,fetch,error",
    [
        ("mfa", "fetch_user_mfa", "Error fetching user MFA"),
        ("groups", "fetch_user_groups", "Error fetching user groups"),
        ("admin_roles", "fetch_user_admin_roles", "Error fetching user admin roles"),
    ],
)
async def test_fetch_user_fields_raise_on_a_graph_error_other_than_403_or_404(
    test_entra_id_asset_connector, field, fetch, error
):
    """An outage or throttling is not a missing permission: it still stops the user."""
    # Arrange
    test_entra_id_asset_connector._client = graph_client_denying(field, status=503)

    # Act & Assert
    with pytest.raises(ValueError, match=error):
        await getattr(test_entra_id_asset_connector, fetch)("user1")
    warnings = [
        call for call in test_entra_id_asset_connector.log.call_args_list if call.kwargs.get("level") == "warning"
    ]
    assert warnings == []
