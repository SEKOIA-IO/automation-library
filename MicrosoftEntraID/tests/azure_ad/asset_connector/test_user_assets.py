import datetime
import json
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest
from kiota_abstractions.api_error import APIError
from msgraph.generated.models.group import Group
from msgraph.generated.models.microsoft_authenticator_authentication_method import (
    MicrosoftAuthenticatorAuthenticationMethod,
)
from msgraph.generated.models.password_authentication_method import PasswordAuthenticationMethod
from msgraph.generated.models.phone_authentication_method import PhoneAuthenticationMethod
from msgraph.generated.models.software_oath_authentication_method import SoftwareOathAuthenticationMethod
from msgraph.generated.models.user import User
from sekoia_automation.asset_connector.models.ocsf.user import UserTypeId, UserTypeStr

from microsoft_entra_id_modules.azure_ad.asset_connector import user_assets
from microsoft_entra_id_modules.azure_ad.asset_connector.user_assets import (
    EntraIDAssetConnector,
    EntraIDAssetConnectorConfiguration,
)
from microsoft_entra_id_modules.azure_ad.module import AzureADModule


@pytest.fixture
def test_entra_id_asset_connector(symphony_storage):
    module = AzureADModule()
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
    Returns a mock GraphServiceClient with users.get() async method returning a mock response
    with .value = mock_user_list and .odata_next_link = None.
    """
    mock_users = MagicMock()
    mock_users.get = AsyncMock(return_value=MagicMock(value=mock_user_list, odata_next_link=None))
    mock_client.users = mock_users
    return mock_client


def mock_graph_service_client_by_user_id(mock_client, mock_user):
    """
    Returns a mock GraphServiceClient with users.by_user_id() async method returning a mock response
    with .value = mock_user and .odata_next_link = None.
    """
    mock_by_user_id = MagicMock()
    mock_by_user_id.get = AsyncMock(return_value=mock_user)
    mock_users = MagicMock()
    mock_users.by_user_id.return_value = mock_by_user_id
    mock_client.users = mock_users
    return mock_client


def test_configuration(test_entra_id_asset_connector):
    assert test_entra_id_asset_connector.module.configuration.tenant_id == "fake_tenant_id"
    assert test_entra_id_asset_connector.module.configuration.client_id == "fake_client_id"
    assert test_entra_id_asset_connector.module.configuration.client_secret == "fake_client_secret"


def test_map_fields(test_entra_id_asset_connector):
    # Mocking the UserOCSFModel and UserOCSF for testing
    from msgraph.generated.models.user import User

    # Mocking the user and groups
    asset_user = User(
        user_principal_name="testuser@example.com",
        id="user_id",
        display_name="Test User",
        mail="testuser@example.com",
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.UTC),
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

    # Mocking the user without company name or office location
    asset_user = User(
        user_principal_name="testuser@example.com",
        id="user_id",
        display_name="Test User",
        mail="testuser@example.com",
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.UTC),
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
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.UTC),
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
async def test_fetch_new_users(test_entra_id_asset_connector):
    # Arrange
    from msgraph.generated.models.user import User

    # Create mock users returned by Graph API
    mock_user1 = User(
        id="user1",
        user_principal_name="user1@example.com",
        display_name="User One",
        mail="user1@example.com",
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.UTC),
    )
    mock_user2 = User(
        id="user2",
        user_principal_name="user2@example.com",
        display_name="User Two",
        mail="user2@example.com",
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.UTC),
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
        make_graph_user("user1", datetime.datetime(2022, 1, 1, tzinfo=datetime.UTC))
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
    same_date = datetime.datetime(2023, 1, 1, tzinfo=datetime.UTC)
    test_entra_id_asset_connector.record_new_user(
        make_graph_user("older", datetime.datetime(2022, 1, 1, tzinfo=datetime.UTC))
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
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.UTC),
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
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.UTC),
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


def test_map_fields_enrichment_with_sign_in_activity(test_entra_id_asset_connector):
    """Test that enrichments include last_logon when sign_in_activity is present."""
    from msgraph.generated.models.sign_in_activity import SignInActivity
    from msgraph.generated.models.user import User

    sign_in_activity = SignInActivity()
    sign_in_activity.last_sign_in_date_time = datetime.datetime(2025, 12, 1, 10, 0, 0, tzinfo=datetime.UTC)

    asset_user = User(
        user_principal_name="testuser@example.com",
        id="user_id",
        display_name="Test User",
        mail="testuser@example.com",
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.UTC),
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
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.UTC),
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
        created_date_time=datetime.datetime(2025, 7, 18, 14, 26, 43, tzinfo=datetime.UTC),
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
        make_graph_user("user1", datetime.datetime(2022, 1, 1, tzinfo=datetime.UTC))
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
    descriptor = json.loads((Path(__file__).parents[3] / "connector_entra_id_user_assets.json").read_text())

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
    checkpoint = datetime.datetime(2024, 5, 6, 12, 0, 0, tzinfo=datetime.UTC)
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
            value=[make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC))],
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
    last_date = datetime.datetime(2024, 3, 1, tzinfo=datetime.UTC)
    test_entra_id_asset_connector.list_users = mock_list_users(
        [
            make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC)),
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
        [make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC))]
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
            make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC)),
            make_graph_user("user2", datetime.datetime(2024, 3, 1, tzinfo=datetime.UTC)),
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
        [make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC))]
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
    shared_date = datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC)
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
    date = datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC)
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
        [make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC))]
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
        [make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC))]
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
            make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC)),
            make_graph_user("user2", datetime.datetime(2024, 3, 1, tzinfo=datetime.UTC)),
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
        [make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC))],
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
    last_date = datetime.datetime(2024, 4, 1, tzinfo=datetime.UTC)
    test_entra_id_asset_connector.list_users = mock_list_users(
        [
            make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC)),
            make_graph_user("restricted", datetime.datetime(2024, 3, 1, tzinfo=datetime.UTC)),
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
        [make_graph_user("restricted", datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC))]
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
    restricted_date = datetime.datetime(2024, 3, 1, tzinfo=datetime.UTC)
    test_entra_id_asset_connector.list_users = mock_list_users(
        [
            make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC)),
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
    dates = [datetime.datetime(2024, month, 1, tzinfo=datetime.UTC) for month in (1, 2, 3)]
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
    user = make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC))
    test_entra_id_asset_connector.fetch_user = failing_fetch_user_for("user1", status=503)

    # Act / Assert
    with pytest.raises(ValueError, match="Error fetching user MFA"):
        await test_entra_id_asset_connector.fetch_user_or_skip(user)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [403, 404])
async def test_fetch_user_or_skip_skips_users_graph_refuses(test_entra_id_asset_connector, status):
    # Arrange
    user = make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC))
    test_entra_id_asset_connector.fetch_user = failing_fetch_user_for("user1", status=status)

    # Act / Assert
    assert await test_entra_id_asset_connector.fetch_user_or_skip(user) is None


@pytest.mark.asyncio
async def test_fetch_refreshed_users_walks_on_when_users_without_creation_date_cannot_be_listed(
    test_entra_id_asset_connector,
):
    """A rejected `createdDateTime eq null` query must not hold back the dated walk."""
    # Arrange
    configure_refresh(test_entra_id_asset_connector, 2)
    dated = mock_list_users([make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC))])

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
    new_user = make_graph_user("new", datetime.datetime(2024, 5, 1, tzinfo=datetime.UTC))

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


# Per-user enrichment


def graph_page(items, next_link=None):
    return MagicMock(value=items, odata_next_link=next_link)


def graph_group(group_id: str) -> Group:
    return Group(id=group_id, display_name=f"Group {group_id}")


def test_client_is_built_once_from_the_module_configuration(test_entra_id_asset_connector):
    credentials, client = Mock(), Mock()

    with patch.object(user_assets, "create_graph_client", return_value=(credentials, client)) as create:
        assert test_entra_id_asset_connector.client is client
        assert test_entra_id_asset_connector.client is client

    create.assert_called_once_with(
        tenant_id="fake_tenant_id", client_id="fake_client_id", client_secret="fake_client_secret"
    )
    assert test_entra_id_asset_connector._credentials is credentials


@pytest.mark.parametrize(
    "pages, expected_group_ids",
    [
        pytest.param([graph_page([graph_group("1")])], ["1"], id="one-page"),
        pytest.param([graph_page([])], [], id="empty"),
        pytest.param([None], [], id="no-response"),
        pytest.param([graph_page([graph_group("1"), MagicMock()])], ["1"], id="non-group-members"),
        pytest.param(
            [graph_page([graph_group("1")], "page-2"), graph_page([graph_group("2"), MagicMock()])],
            ["1", "2"],
            id="pagination",
        ),
        pytest.param(
            [graph_page([graph_group("1")], "page-2"), graph_page([], "page-3"), graph_page([graph_group("3")])],
            ["1", "3"],
            id="empty-page-in-the-middle",
        ),
        pytest.param([graph_page([graph_group("1")], "page-2"), None], ["1"], id="next-page-missing"),
    ],
)
@pytest.mark.asyncio
async def test_fetch_user_groups(test_entra_id_asset_connector, pages, expected_group_ids):
    member_of = MagicMock()
    member_of.get = AsyncMock(return_value=pages[0])
    member_of.with_url.return_value.get = AsyncMock(side_effect=pages[1:])
    client = MagicMock()
    client.users.by_user_id.return_value.member_of = member_of
    test_entra_id_asset_connector.client = client

    groups = await test_entra_id_asset_connector.fetch_user_groups("user-id")

    assert [(group.uid, group.name) for group in groups] == [(gid, f"Group {gid}") for gid in expected_group_ids]
    client.users.by_user_id.assert_called_with("user-id")


@pytest.mark.parametrize(
    "methods, expected",
    [
        pytest.param([MicrosoftAuthenticatorAuthenticationMethod()], True, id="authenticator"),
        pytest.param([SoftwareOathAuthenticationMethod()], True, id="software-oath"),
        pytest.param([PhoneAuthenticationMethod()], True, id="phone"),
        pytest.param([PasswordAuthenticationMethod(), PhoneAuthenticationMethod()], True, id="password-then-phone"),
        pytest.param([PasswordAuthenticationMethod()], False, id="password-only"),
        pytest.param([], False, id="no-methods"),
        pytest.param(None, False, id="no-response"),
    ],
)
@pytest.mark.asyncio
async def test_fetch_user_mfa(test_entra_id_asset_connector, methods, expected):
    client = MagicMock()
    client.users.by_user_id.return_value.authentication.methods.get = AsyncMock(
        return_value=None if methods is None else graph_page(methods)
    )
    test_entra_id_asset_connector.client = client

    assert await test_entra_id_asset_connector.fetch_user_mfa("user-id") is expected


@pytest.mark.parametrize(
    "roles, expected",
    [([MagicMock()], True), ([], False), (None, False)],
)
@pytest.mark.asyncio
async def test_fetch_user_admin_roles(test_entra_id_asset_connector, roles, expected):
    client = MagicMock()
    client.users.by_user_id.return_value.transitive_member_of.graph_directory_role.get = AsyncMock(
        return_value=None if roles is None else graph_page(roles)
    )
    test_entra_id_asset_connector.client = client

    assert await test_entra_id_asset_connector.fetch_user_admin_roles("user-id") is expected


@pytest.mark.parametrize(
    "method, request_path, message",
    [
        ("fetch_user_groups", ["member_of"], "Error fetching user groups"),
        ("fetch_user_mfa", ["authentication", "methods"], "Error fetching user MFA"),
        (
            "fetch_user_admin_roles",
            ["transitive_member_of", "graph_directory_role"],
            "Error fetching user admin roles",
        ),
    ],
)
@pytest.mark.asyncio
async def test_fetch_user_details_wrap_graph_errors(test_entra_id_asset_connector, method, request_path, message):
    client = MagicMock()
    request_builder = client.users.by_user_id.return_value
    for attribute in request_path:
        request_builder = getattr(request_builder, attribute)
    request_builder.get = AsyncMock(side_effect=Exception("API Error"))
    test_entra_id_asset_connector.client = client

    with pytest.raises(ValueError, match=f"{message}: API Error"):
        await getattr(test_entra_id_asset_connector, method)("user-id")


@pytest.mark.parametrize(
    "user_id, expected_details",
    [("user-id", (True, ["group"], True)), (None, (False, [], False))],
)
@pytest.mark.asyncio
async def test_fetch_user_enriches_users_with_an_id(test_entra_id_asset_connector, user_id, expected_details):
    user = User(id=user_id, user_principal_name="user@example.com")
    connector = test_entra_id_asset_connector
    connector.fetch_user_mfa = AsyncMock(return_value=True)
    connector.fetch_user_groups = AsyncMock(return_value=["group"])
    connector.fetch_user_admin_roles = AsyncMock(return_value=True)
    connector.map_fields = MagicMock()

    assert await connector.fetch_user(user) is connector.map_fields.return_value

    connector.map_fields.assert_called_once_with(user, *expected_details)
    for fetch in (connector.fetch_user_mfa, connector.fetch_user_groups, connector.fetch_user_admin_roles):
        assert fetch.await_args_list == ([((user_id,),)] if user_id else [])


@pytest.mark.parametrize("has_credentials", [True, False])
@pytest.mark.asyncio
async def test_close_client(test_entra_id_asset_connector, has_credentials):
    credentials = AsyncMock() if has_credentials else None
    test_entra_id_asset_connector._credentials = credentials
    test_entra_id_asset_connector._client = MagicMock()

    await test_entra_id_asset_connector.close_client()

    if credentials is not None:
        credentials.close.assert_awaited_once_with()
    assert test_entra_id_asset_connector._credentials is None
    assert test_entra_id_asset_connector._client is None


@pytest.mark.parametrize(
    "user_principal_name, expected_domain",
    [("testuser@example.com", "example.com"), ("testuser", None)],
)
def test_map_fields_extracts_the_domain(test_entra_id_asset_connector, user_principal_name, expected_domain):
    user = User(id="user_id", user_principal_name=user_principal_name)

    assert test_entra_id_asset_connector.map_fields(user, False, [], False).user.domain == expected_domain


@pytest.mark.parametrize(
    "employee_type, is_admin, expected_type_id, expected_type",
    [
        ("Administrator", True, UserTypeId.ADMIN, UserTypeStr.ADMIN),
        ("Service Account", False, UserTypeId.USER, UserTypeStr.USER),
    ],
)
def test_map_fields_detects_the_user_type(
    test_entra_id_asset_connector, employee_type, is_admin, expected_type_id, expected_type
):
    user = User(id="user_id", user_principal_name="user@example.com", employee_type=employee_type)

    result = test_entra_id_asset_connector.map_fields(user, False, [], is_admin)

    assert result.user.type_id == expected_type_id
    assert result.user.type == expected_type


# Refresh walk


def graph_api_error(status: int) -> APIError:
    return APIError(message="Graph error", response_status_code=status)


def wrapped(error: BaseException) -> ValueError:
    try:
        raise error
    except BaseException as cause:
        try:
            raise ValueError("wrapped") from cause
        except ValueError as wrapper:
            return wrapper


@pytest.mark.parametrize(
    "error, expected",
    [
        pytest.param(graph_api_error(403), True, id="forbidden"),
        pytest.param(graph_api_error(404), True, id="not-found"),
        pytest.param(graph_api_error(503), False, id="outage"),
        pytest.param(wrapped(graph_api_error(404)), True, id="wrapped-not-found"),
        pytest.param(wrapped(graph_api_error(429)), False, id="wrapped-throttling"),
        pytest.param(ValueError("no graph error"), False, id="not-a-graph-error"),
        pytest.param(wrapped(ValueError("no graph error")), False, id="wrapped-not-a-graph-error"),
    ],
)
def test_is_unreadable_user_error(error, expected):
    assert EntraIDAssetConnector.is_unreadable_user_error(error) is expected


@pytest.mark.parametrize(
    "cursor, completed_at, expected_cursor, expected_completed_at",
    [
        (None, None, None, 0.0),
        ("2024-02-01T00:00:00+00:00", None, "2024-02-01T00:00:00+00:00", 0.0),
        (None, 1234.5, None, 1234.5),
        ("", 1234.5, None, 1234.5),
    ],
)
def test_save_refresh_progress(
    test_entra_id_asset_connector, cursor, completed_at, expected_cursor, expected_completed_at
):
    test_entra_id_asset_connector.save_refresh_progress(cursor, completed_at)

    assert test_entra_id_asset_connector.refresh_cursor_date == expected_cursor
    assert test_entra_id_asset_connector.last_refresh_completed_at == expected_completed_at


@pytest.mark.parametrize(
    "users, cursor, expected",
    [
        pytest.param(
            [make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC))], None, "", id="end"
        ),
        pytest.param(
            [make_graph_user("user1", None), make_graph_user("user2", None)], None, "", id="undated-last-user"
        ),
        pytest.param(
            [
                make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC)),
                make_graph_user("user2", datetime.datetime(2024, 3, 1, tzinfo=datetime.UTC)),
            ],
            None,
            "2024-03-01T00:00:00+00:00",
            id="next-slice",
        ),
    ],
)
def test_next_refresh_cursor(test_entra_id_asset_connector, users, cursor, expected):
    assert test_entra_id_asset_connector.next_refresh_cursor(users, cursor, slice_size=2) == expected


@pytest.mark.asyncio
async def test_list_users_handles_a_missing_response(test_entra_id_asset_connector):
    client = MagicMock()
    client.users.get = AsyncMock(return_value=None)
    test_entra_id_asset_connector.client = client

    assert [user async for user in test_entra_id_asset_connector.list_users("createdDateTime eq null")] == []


@pytest.mark.parametrize(
    "failing_user, expected_uids, expected_cursor",
    [
        ("user1", [], None),
        ("user2", ["user1"], "2024-02-01T00:00:00+00:00"),
    ],
)
@pytest.mark.asyncio
async def test_fetch_refreshed_users_stops_before_a_user_failing_on_an_outage(
    test_entra_id_asset_connector, failing_user, expected_uids, expected_cursor
):
    """An outage stops the walk at the failing user: the cursor does not move past it."""
    configure_refresh(test_entra_id_asset_connector, 3)
    test_entra_id_asset_connector.list_users = mock_list_users(
        [
            make_graph_user("user1", datetime.datetime(2024, 2, 1, tzinfo=datetime.UTC)),
            make_graph_user("user2", datetime.datetime(2024, 3, 1, tzinfo=datetime.UTC)),
            make_graph_user("user3", datetime.datetime(2024, 4, 1, tzinfo=datetime.UTC)),
        ]
    )
    test_entra_id_asset_connector.fetch_user = failing_fetch_user_for(failing_user, status=503)

    assets = [asset async for asset in test_entra_id_asset_connector.fetch_refreshed_users(set())]
    await test_entra_id_asset_connector.update_checkpoint()

    assert uids(assets) == expected_uids
    assert test_entra_id_asset_connector.refresh_cursor_date == expected_cursor
    assert test_entra_id_asset_connector.last_refresh_completed_at == 0.0


@pytest.mark.asyncio
async def test_get_assets_pushes_assets_without_uid(test_entra_id_asset_connector):
    asset_without_uid = MagicMock()
    asset_without_uid.user.uid = None

    async def fetch_new_users(last_run_date=None):
        yield asset_without_uid

    test_entra_id_asset_connector.fetch_new_users = fetch_new_users
    test_entra_id_asset_connector.fetch_refreshed_users = Mock(return_value=empty_async_generator())

    assert [asset async for asset in test_entra_id_asset_connector.get_assets()] == [asset_without_uid]
    test_entra_id_asset_connector.fetch_refreshed_users.assert_called_once_with(set())
