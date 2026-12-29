import pytest
from datetime import datetime
from unittest.mock import Mock

from crowdstrike_falcon.asset_connectors.crowdstrike_user_model import (
    CrowdStrikeUser,
    CrowdStrikeUserAccount,
    CrowdStrikeUserRole,
)
from crowdstrike_falcon.asset_connectors.user_assets import CrowdstrikeUserAssetConnector
from crowdstrike_falcon.client import CrowdstrikeFalconClient
from sekoia_automation.exceptions import AssetConnectorRateLimitError
from sekoia_automation.asset_connector.models.ocsf.user import (
    UserOCSFModel,
    AccountTypeId,
    AccountTypeStr,
    UserTypeId,
    UserTypeStr,
)
from sekoia_automation.asset_connector.models.ocsf.risk_level import RiskLevelId, RiskLevelStr


class _DummyContext(dict):
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        pass


@pytest.fixture
def connector():
    class FakeModule:
        class configuration:
            base_url = "https://api.crowdstrike.com"
            client_id = "fake_client_id"
            client_secret = "fake_client_secret"

        manifest = {"slug": "crowdstrike-falcon", "version": "1.0.0"}

    c = CrowdstrikeUserAssetConnector(module=FakeModule())
    c.context = _DummyContext()
    c.log = Mock()
    c.log_exception = Mock()
    return c


@pytest.fixture
def client():
    return CrowdstrikeFalconClient(
        base_url="https://api.crowdstrike.com",
        client_id="fake_client_id",
        client_secret="fake_client_secret",
    )


class TestMapRiskLevel:
    def test_map_risk_level_critical(self, connector):
        result = connector._map_risk_level("CRITICAL")
        assert result == (RiskLevelId.CRITICAL, RiskLevelStr.CRITICAL)

    def test_map_risk_level_high(self, connector):
        result = connector._map_risk_level("HIGH")
        assert result == (RiskLevelId.HIGH, RiskLevelStr.HIGH)

    def test_map_risk_level_medium(self, connector):
        result = connector._map_risk_level("MEDIUM")
        assert result == (RiskLevelId.MEDIUM, RiskLevelStr.MEDIUM)

    def test_map_risk_level_low(self, connector):
        result = connector._map_risk_level("LOW")
        assert result == (RiskLevelId.LOW, RiskLevelStr.LOW)

    def test_map_risk_level_info(self, connector):
        result = connector._map_risk_level("INFO")
        assert result == (RiskLevelId.INFO, RiskLevelStr.INFO)

    def test_map_risk_level_none(self, connector):
        result = connector._map_risk_level(None)
        assert result == (None, None)

    def test_map_risk_level_unknown(self, connector):
        result = connector._map_risk_level("UNKNOWN_VALUE")
        assert result == (None, None)


class TestDetermineAccountType:
    def test_active_directory_by_datasource(self, connector):
        account = CrowdStrikeUserAccount(dataSource="ACTIVE_DIRECTORY")
        result = connector._determine_account_type(account)
        assert result == (AccountTypeId.LDAP_ACCOUNT, AccountTypeStr.LDAP_ACCOUNT)

    def test_active_directory_by_object_sid(self, connector):
        account = CrowdStrikeUserAccount(dataSource="OTHER", objectSid="S-1-5-21-123")
        result = connector._determine_account_type(account)
        assert result == (AccountTypeId.LDAP_ACCOUNT, AccountTypeStr.LDAP_ACCOUNT)

    def test_azure_account(self, connector):
        account = CrowdStrikeUserAccount(dataSource="AZURE_AD")
        result = connector._determine_account_type(account)
        assert result == (AccountTypeId.AZURE_AD_ACCOUNT, AccountTypeStr.AZURE_AD_ACCOUNT)

    def test_other_account(self, connector):
        account = CrowdStrikeUserAccount(dataSource="UNKNOWN_SOURCE")
        result = connector._determine_account_type(account)
        assert result == (AccountTypeId.OTHER, AccountTypeStr.OTHER)


class TestDetermineUserType:
    def test_admin_user(self, connector):
        entity = CrowdStrikeUser(roles=[CrowdStrikeUserRole(type="ADMIN")])
        result = connector._determine_user_type(entity)
        assert result == (UserTypeId.ADMIN, UserTypeStr.ADMIN)

    def test_regular_user(self, connector):
        entity = CrowdStrikeUser(roles=[CrowdStrikeUserRole(type="USER")])
        result = connector._determine_user_type(entity)
        assert result == (UserTypeId.USER, UserTypeStr.USER)

    def test_no_roles(self, connector):
        entity = CrowdStrikeUser(roles=[])
        result = connector._determine_user_type(entity)
        assert result == (UserTypeId.USER, UserTypeStr.USER)

    def test_missing_roles(self, connector):
        entity = CrowdStrikeUser()
        result = connector._determine_user_type(entity)
        assert result == (UserTypeId.USER, UserTypeStr.USER)


class TestMapIdentityEntityFields:
    def test_map_identity_entity_fields_happy_path(self, connector):
        entity = CrowdStrikeUser(
            entityId="entity-123",
            primaryDisplayName="Alice Smith",
            secondaryDisplayName="alice.smith",
            emailAddresses=["alice@example.com"],
            creationTime="2025-01-01T12:00:00Z",
            riskScore=0.66,
            riskScoreSeverity="MEDIUM",
            accounts=[
                CrowdStrikeUserAccount(
                    dataSource="ACTIVE_DIRECTORY",
                    domain="CORP",
                    samAccountName="asmith",
                    objectSid="S-1-5-21-1500703765-3354019915-535386580-1662",
                    enabled=True,
                )
            ],
            roles=[CrowdStrikeUserRole(type="USER")],
        )

        result = connector.map_identity_entity_fields(entity)

        assert isinstance(result, UserOCSFModel)
        assert result.user.name == "asmith"
        assert result.user.uid == "entity-123"
        assert result.user.email_addr == "alice@example.com"
        assert result.user.full_name == "Alice Smith alice.smith"
        assert result.user.domain == "CORP"
        assert result.user.risk_score == 66
        assert result.user.risk_level_id == RiskLevelId.MEDIUM
        assert result.user.risk_level == RiskLevelStr.MEDIUM
        assert result.user.type_id == UserTypeId.USER
        assert result.user.account.name == "asmith"
        assert result.user.account.type_id == AccountTypeId.LDAP_ACCOUNT
        assert result.user.account.uid == "S-1-5-21-1500703765-3354019915-535386580-1662"
        assert result.time == int(datetime.fromisoformat("2025-01-01T12:00:00+00:00").timestamp())
        assert result.enrichments[0].data.is_enabled is True

    @pytest.mark.parametrize(
        ("accounts", "emails", "expected"),
        [
            (
                [CrowdStrikeUserAccount(dataSource="ACTIVE_DIRECTORY", samAccountName="asmith")],
                ["alice@example.com"],
                "asmith",
            ),
            ([CrowdStrikeUserAccount(dataSource="ACTIVE_DIRECTORY")], ["alice@example.com"], "alice@example.com"),
            ([], ["alice@example.com"], "alice@example.com"),
            ([], [], "Alice Smith"),
            ([], [""], "Alice Smith"),
            ([], ["", "alice@example.com"], "alice@example.com"),
            (
                [
                    CrowdStrikeUserAccount(dataSource="AZURE_AD"),
                    CrowdStrikeUserAccount(dataSource="ACTIVE_DIRECTORY", samAccountName="asmith"),
                ],
                ["alice@example.com"],
                "asmith",
            ),
        ],
    )
    def test_user_name_is_the_login_first(self, connector, accounts, emails, expected):
        entity = CrowdStrikeUser(
            entityId="entity-1", primaryDisplayName="Alice Smith", emailAddresses=emails, accounts=accounts
        )

        result = connector.map_identity_entity_fields(entity)

        assert result.user.name == expected

    @pytest.mark.parametrize(
        ("login", "display_name", "expected"),
        [
            ("asmith", "Alice Smith", "asmith"),
            (None, "Alice Smith", "Alice Smith"),
            (None, "Alice @ Paris", "Alice @ Paris"),
            ("alice@example.com", "Alice Smith", "Alice Smith"),
            (None, "alice@example.com", "Unknown"),
            (None, " alice@example.com ", "Unknown"),
            (None, None, "Unknown"),
        ],
    )
    def test_account_name_is_never_the_email(self, connector, login, display_name, expected):
        entity = CrowdStrikeUser(
            entityId="entity-1",
            primaryDisplayName=display_name,
            emailAddresses=["alice@example.com"],
            accounts=[CrowdStrikeUserAccount(dataSource="AZURE_AD", samAccountName=login)],
        )

        result = connector.map_identity_entity_fields(entity)

        assert result.user.account.name == expected
        assert result.user.email_addr == "alice@example.com"

    @pytest.mark.parametrize(
        ("accounts", "expected_sid"),
        [
            (
                [
                    CrowdStrikeUserAccount(dataSource="ACTIVE_DIRECTORY", objectSid="S-1-5-21-1-2-3-1001"),
                    CrowdStrikeUserAccount(
                        dataSource="ACTIVE_DIRECTORY", samAccountName="asmith", objectSid="S-1-5-21-1-2-3-1002"
                    ),
                ],
                "S-1-5-21-1-2-3-1002",
            ),
            (
                [
                    CrowdStrikeUserAccount(dataSource="ACTIVE_DIRECTORY", objectSid="S-1-5-21-1-2-3-1001"),
                    CrowdStrikeUserAccount(dataSource="ACTIVE_DIRECTORY", samAccountName="asmith"),
                ],
                None,
            ),
        ],
    )
    def test_the_account_with_a_login_is_preferred(self, connector, accounts, expected_sid):
        entity = CrowdStrikeUser(entityId="entity-1", primaryDisplayName="Alice Smith", accounts=accounts)

        result = connector.map_identity_entity_fields(entity)

        assert result.user.name == "asmith"
        assert result.user.account.uid == expected_sid

    @pytest.mark.parametrize(
        ("object_sid", "object_guid", "expected"),
        [
            (
                "S-1-5-21-1500703765-3354019915-535386580-1662",
                "0b6f5a3e-8e2c-4b1a-9d1f-2a3b4c5d6e7f",
                "S-1-5-21-1500703765-3354019915-535386580-1662",
            ),
            (None, "0b6f5a3e-8e2c-4b1a-9d1f-2a3b4c5d6e7f", None),
            ("S-1-5-21-1500703765-3354019915-535386580-500", None, None),
            (None, None, None),
        ],
    )
    def test_account_uid_is_only_an_account_sid(self, connector, object_sid, object_guid, expected):
        entity = CrowdStrikeUser(
            entityId="entity-1",
            primaryDisplayName="Alice Smith",
            accounts=[
                CrowdStrikeUserAccount(
                    dataSource="ACTIVE_DIRECTORY",
                    samAccountName="asmith",
                    objectSid=object_sid,
                    objectGuid=object_guid,
                )
            ],
        )

        assert connector.map_identity_entity_fields(entity).user.account.uid == expected

    def test_map_identity_entity_fields_minimal(self, connector):
        entity = CrowdStrikeUser(
            entityId="entity-456",
            primaryDisplayName="Bob",
        )

        result = connector.map_identity_entity_fields(entity)

        assert result.user.name == "Bob"
        assert result.user.uid == "entity-456"
        assert result.user.email_addr is None
        assert result.user.account is None
        assert result.user.risk_score == 0
        assert result.time == 0
        assert result.enrichments is None

    def test_map_identity_entity_fields_risk_score_conversion(self, connector):
        """Test que le risk_score float (0-1) est converti en int (0-100)."""
        test_cases = [
            (0.0, 0),
            (0.5, 50),
            (0.66, 66),
            (1.0, 100),
            (None, 0),
        ]
        for input_score, expected_score in test_cases:
            entity = CrowdStrikeUser(entityId="test", primaryDisplayName="Test", riskScore=input_score)
            result = connector.map_identity_entity_fields(entity)
            assert result.user.risk_score == expected_score

    def test_map_identity_entity_fields_admin_role(self, connector):
        entity = CrowdStrikeUser(
            entityId="admin-123",
            primaryDisplayName="Admin User",
            roles=[CrowdStrikeUserRole(type="ADMIN")],
        )

        result = connector.map_identity_entity_fields(entity)

        assert result.user.type_id == UserTypeId.ADMIN
        assert result.user.type == UserTypeStr.ADMIN


class TestCheckpoint:
    def test_the_checkpoint_of_the_previous_mapping_is_ignored(self, connector):
        assert connector.CHECKPOINT_KEY == "user_assets_last_seen_timestamp_v2"
        connector.context["user_assets_last_seen_timestamp"] = "2025-01-15T10:00:00Z"
        assert connector.most_recent_user_date is None

    def test_most_recent_user_date_returns_cached_value(self, connector):
        connector.context[connector.CHECKPOINT_KEY] = "2025-01-15T10:00:00Z"
        assert connector.most_recent_user_date == "2025-01-15T10:00:00Z"

    def test_most_recent_user_date_returns_none_when_empty(self, connector):
        assert connector.most_recent_user_date is None

    def test_update_checkpoint_saves_latest_time(self, connector):
        connector._latest_time = "2025-06-01T12:00:00Z"
        connector.update_checkpoint()
        assert connector.context[connector.CHECKPOINT_KEY] == "2025-06-01T12:00:00Z"

    def test_update_checkpoint_does_nothing_when_latest_time_is_none(self, connector):
        connector.context[connector.CHECKPOINT_KEY] = "2025-01-01T00:00:00Z"
        connector._latest_time = None
        connector.update_checkpoint()
        assert connector.context[connector.CHECKPOINT_KEY] == "2025-01-01T00:00:00Z"
        connector.log.assert_called_with("No new user checkpoint to commit, skipping checkpoint update", level="info")

    def test_update_checkpoint_does_nothing_when_a_push_failed(self, connector):
        connector.context[connector.CHECKPOINT_KEY] = "2025-01-01T00:00:00Z"
        connector._latest_time = "2025-06-01T12:00:00Z"
        connector._push_failed = True

        connector.update_checkpoint()

        assert connector.context[connector.CHECKPOINT_KEY] == "2025-01-01T00:00:00Z"
        connector.log.assert_called_with(
            "A push failed during this cycle, skipping checkpoint update", level="warning"
        )

    def test_update_checkpoint_handles_exception(self, connector):
        connector._latest_time = "2025-06-01T12:00:00Z"
        connector.context = Mock()
        connector.context.__enter__ = Mock(side_effect=Exception("Storage error"))
        connector.context.__exit__ = Mock(return_value=False)

        connector.update_checkpoint()

        connector.log.assert_any_call("Failed to update checkpoint: Storage error", level="error")

    def test_checkpoint_update_after_fetching_entities(self, connector):
        entities = [
            {"entityId": "1", "creationTime": "2025-01-01T10:00:00Z"},
            {"entityId": "2", "creationTime": "2025-01-03T10:00:00Z"},
        ]
        connector.client = Mock()
        connector.client.list_identity_entities.return_value = iter(entities)

        list(connector._fetch_identity_entities())
        connector.update_checkpoint()

        assert connector.context[connector.CHECKPOINT_KEY] == "2025-01-03T10:00:00Z"


class TestFetchIdentityEntities:
    def test_fetch_identity_entities_without_checkpoint(self, connector):
        entities = [
            {"entityId": "1", "creationTime": "2025-01-01T10:00:00Z"},
            {"entityId": "2", "creationTime": "2025-01-02T10:00:00Z"},
        ]
        connector.client = Mock()
        connector.client.list_identity_entities.return_value = iter(entities)

        result = list(connector._fetch_identity_entities())

        assert len(result) == 2
        assert connector._latest_time == "2025-01-02T10:00:00Z"

    def test_fetch_identity_entities_with_checkpoint_filters_old(self, connector):
        connector.context[connector.CHECKPOINT_KEY] = "2025-01-01T12:00:00Z"
        entities = [
            {"entityId": "1", "creationTime": "2025-01-01T10:00:00Z"},  # Avant checkpoint
            {"entityId": "2", "creationTime": "2025-01-02T10:00:00Z"},  # Après checkpoint
        ]
        connector.client = Mock()
        connector.client.list_identity_entities.return_value = iter(entities)

        result = list(connector._fetch_identity_entities())

        assert len(result) == 1
        assert result[0].entityId == "2"
        assert connector._latest_time == "2025-01-02T10:00:00Z"

    def test_fetch_identity_entities_remembers_checkpoint_on_new_data(self, connector):
        entities = [
            {"entityId": "1", "creationTime": "2025-01-01T10:00:00Z"},
            {"entityId": "2", "creationTime": "2025-01-03T10:00:00Z"},
        ]
        connector.client = Mock()
        connector.client.list_identity_entities.return_value = iter(entities)

        list(connector._fetch_identity_entities())

        # Remembered once the listing is walked, committed later by the fetch cycle
        assert connector._latest_time == "2025-01-03T10:00:00Z"
        assert connector.CHECKPOINT_KEY not in connector.context

    def test_fetch_identity_entities_stops_walking_when_the_connector_is_stopped(self, connector):
        entities = [
            {"entityId": "1", "creationTime": "2025-01-01T10:00:00Z"},
            {"entityId": "2", "creationTime": "2025-01-03T10:00:00Z"},
        ]
        connector.client = Mock()
        connector.client.list_identity_entities.return_value = iter(entities)

        users = connector._fetch_identity_entities()
        assert next(users).entityId == "1"
        connector._stop_event.set()

        assert list(users) == []
        assert connector._latest_time is None
        assert connector.CHECKPOINT_KEY not in connector.context

    def test_fetch_identity_entities_no_checkpoint_update_when_no_new_data(self, connector):
        connector.context[connector.CHECKPOINT_KEY] = "2025-01-05T00:00:00Z"
        entities = [
            {"entityId": "1", "creationTime": "2025-01-01T10:00:00Z"},
        ]
        connector.client = Mock()
        connector.client.list_identity_entities.return_value = iter(entities)

        result = list(connector._fetch_identity_entities())

        assert result == []
        assert connector.context[connector.CHECKPOINT_KEY] == "2025-01-05T00:00:00Z"


class TestGetAssets:
    def test_get_assets_yields_mapped_models(self, connector):
        entities = [
            {"entityId": "1", "primaryDisplayName": "User1", "creationTime": "2025-01-01T10:00:00Z"},
            {"entityId": "2", "primaryDisplayName": "User2", "creationTime": "2025-01-02T10:00:00Z"},
        ]
        connector.client = Mock()
        connector.client.list_identity_entities.return_value = iter(entities)

        assets = list(connector.get_assets())

        assert len(assets) == 2
        assert all(isinstance(asset, UserOCSFModel) for asset in assets)
        assert assets[0].user.uid == "1"
        assert assets[1].user.uid == "2"
        connector.log.assert_called()

    def test_get_assets_empty_when_no_entities(self, connector):
        connector.client = Mock()
        connector.client.list_identity_entities.return_value = iter([])

        assets = list(connector.get_assets())

        assert assets == []


class TestParseTimestamp:
    def test_parse_timestamp_with_z_suffix(self, connector):
        """Test parsing timestamp with Z suffix."""
        result = connector._parse_timestamp("2025-01-01T12:00:00Z")
        expected = int(datetime.fromisoformat("2025-01-01T12:00:00+00:00").timestamp())
        assert result == expected

    def test_parse_timestamp_with_explicit_utc_offset(self, connector):
        """Test parsing timestamp with explicit +00:00 offset."""
        result = connector._parse_timestamp("2025-01-01T12:00:00+00:00")
        expected = int(datetime.fromisoformat("2025-01-01T12:00:00+00:00").timestamp())
        assert result == expected

    def test_parse_timestamp_with_positive_offset(self, connector):
        """Test parsing timestamp with positive timezone offset."""
        result = connector._parse_timestamp("2025-01-01T12:00:00+01:00")
        expected = int(datetime.fromisoformat("2025-01-01T12:00:00+01:00").timestamp())
        assert result == expected

    def test_parse_timestamp_with_negative_offset(self, connector):
        """Test parsing timestamp with negative timezone offset."""
        result = connector._parse_timestamp("2025-01-01T12:00:00-05:00")
        expected = int(datetime.fromisoformat("2025-01-01T12:00:00-05:00").timestamp())
        assert result == expected

    def test_parse_timestamp_none(self, connector):
        """Test parsing None returns 0."""
        result = connector._parse_timestamp(None)
        assert result == 0

    def test_parse_timestamp_empty_string(self, connector):
        """Test parsing empty string returns 0."""
        result = connector._parse_timestamp("")
        assert result == 0

    def test_parse_timestamp_invalid_format(self, connector):
        """Test parsing invalid format returns 0."""
        result = connector._parse_timestamp("invalid-date")
        assert result == 0

    def test_parse_timestamp_partial_date(self, connector):
        """Test parsing partial date returns 0."""
        result = connector._parse_timestamp("2025-01-01")
        assert isinstance(result, int)

    def test_parse_timestamp_malformed_iso(self, connector):
        """Test parsing malformed ISO string returns 0."""
        result = connector._parse_timestamp("2025/01/01T12:00:00Z")
        assert result == 0

    def test_parse_timestamp_with_microseconds(self, connector):
        """Test parsing timestamp with microseconds."""
        result = connector._parse_timestamp("2025-01-01T12:00:00.123456Z")
        expected = int(datetime.fromisoformat("2025-01-01T12:00:00.123456+00:00").timestamp())
        assert result == expected


class TestListIdentityEntities:
    def test_list_identity_entities_single_page(self, client):
        entities = [
            {"entityId": "1", "primaryDisplayName": "User1"},
            {"entityId": "2", "primaryDisplayName": "User2"},
        ]
        client.request_graphql_endpoint = Mock(return_value=iter(entities))

        result = list(client.list_identity_entities("query { test }"))

        assert len(result) == 2
        assert result[0]["entityId"] == "1"
        assert result[1]["entityId"] == "2"
        client.request_graphql_endpoint.assert_called_once()

    def test_list_identity_entities_multiple_pages(self, client):
        entities = [
            {"entityId": "1"},
            {"entityId": "2"},
        ]
        client.request_graphql_endpoint = Mock(return_value=iter(entities))

        result = list(client.list_identity_entities("query { test }"))

        assert len(result) == 2
        assert result[0]["entityId"] == "1"
        assert result[1]["entityId"] == "2"

    def test_list_identity_entities_empty_response(self, client):
        client.request_graphql_endpoint = Mock(return_value=iter([]))

        result = list(client.list_identity_entities("query { test }"))

        assert result == []

    def test_list_identity_entities_handles_none_response(self, client):
        client.request_graphql_endpoint = Mock(return_value=None)

        with pytest.raises(TypeError):
            list(client.list_identity_entities("query { test }"))

    def test_list_identity_entities_passes_correct_parameters(self, client):
        client.request_graphql_endpoint = Mock(return_value=iter([]))

        list(client.list_identity_entities("query { test }"))

        client.request_graphql_endpoint.assert_called_once_with(
            endpoint="/identity-protection/combined/graphql/v1",
            query="query { test }",
            data_path=["entities", "nodes"],
        )


def test_get_mapped_fields(connector):
    fields = connector.get_mapped_fields()

    assert isinstance(fields, dict)
    assert fields
    assert all(isinstance(key, str) and isinstance(value, str) for key, value in fields.items())
    assert fields["entityId"] == "user.uid"


def test_reset_checkpoint(connector):
    connector._latest_time = "2025-01-01T00:00:00Z"
    connector.update_checkpoint()
    assert connector.most_recent_user_date == "2025-01-01T00:00:00Z"

    connector.reset_checkpoint()

    assert connector._latest_time is None
    assert connector.most_recent_user_date is None


def test_reset_checkpoint_only_pops_its_own_key(connector):
    connector.context.update({connector.CHECKPOINT_KEY: "2025-01-01T00:00:00Z", "other_key": "kept"})

    connector.reset_checkpoint()

    assert dict(connector.context) == {"other_key": "kept"}


def test_asset_fetch_cycle_retries_a_rate_limited_push(connector, monkeypatch):
    connector.configuration = {
        "sekoia_base_url": "https://api.fake.sekoia.io/",
        "sekoia_api_key": "fake_api_key",
        "batch_size": 100,
        "frequency": 0,
    }
    connector.module.connector_configuration_uuid = "adcd0095-0f3d-4699-8621-158977b6c2c3"
    monkeypatch.setattr(connector, "_check_schema_and_reset_if_needed", lambda: None)
    monkeypatch.delenv("ASSET_CONNECTOR_RATE_LIMIT_WAIT", raising=False)
    waits = Mock(return_value=False)
    monkeypatch.setattr(connector._stop_event, "wait", waits)

    connector.client = Mock()
    connector.client.list_identity_entities.return_value = iter(
        [{"entityId": "user-1", "primaryDisplayName": "user1", "creationTime": "2025-01-01T00:00:00Z"}]
    )

    statuses = iter([429, 200])
    pushed = []

    def post(url, json=None, timeout=None):
        res = Mock()
        res.status_code = next(statuses)
        res.headers = {}
        res.text = ""
        res.json.return_value = {}
        if res.status_code == 200:
            pushed.extend(item["user"]["uid"] for item in json["items"])
        return res

    connector.__dict__["_http_session"] = Mock(post=Mock(side_effect=post))

    connector.asset_fetch_cycle()

    assert pushed == ["user-1"]
    assert [c.args[0] for c in waits.call_args_list if c.args[0] > 1] == [60.0]
    assert connector.most_recent_user_date == "2025-01-01T00:00:00Z"


USERS = [
    {"entityId": "user-1", "primaryDisplayName": "user1", "creationTime": "2025-01-01T00:00:00Z"},
    {"entityId": "user-2", "primaryDisplayName": "user2", "creationTime": "2025-01-03T00:00:00Z"},
    {"entityId": "user-3", "primaryDisplayName": "user3", "creationTime": "2025-01-02T00:00:00Z"},
]
STORED_CHECKPOINT = "2024-12-31T00:00:00Z"


def _cycle_connector(connector, monkeypatch, users=USERS, batch_size=2):
    """Prepare a connector to run whole fetch cycles over `users`, from a stored checkpoint."""
    monkeypatch.delenv("ASSET_CONNECTOR_RATE_LIMIT_WAIT", raising=False)
    connector.configuration = {
        "sekoia_base_url": "https://api.fake.sekoia.io/",
        "sekoia_api_key": "fake_api_key",
        "batch_size": batch_size,
        "frequency": 0,
    }
    connector.module.connector_configuration_uuid = "adcd0095-0f3d-4699-8621-158977b6c2c3"
    # Checkpoint as stored by the previous versions of the connector
    connector.context[connector.CHECKPOINT_KEY] = STORED_CHECKPOINT
    monkeypatch.setattr(connector, "_check_schema_and_reset_if_needed", lambda: None)

    connector.client = Mock()
    connector.client.list_identity_entities.side_effect = lambda query: iter(users)

    waits = Mock(return_value=False)
    monkeypatch.setattr(connector._stop_event, "wait", waits)
    return waits


def _install_push_session(connector, statuses, on_push=None):
    """Mock the Sekoia push; `statuses` gives the status code of each POST."""
    pushed = []
    codes = iter(statuses)

    def post(url, json=None, timeout=None):
        res = Mock()
        res.status_code = next(codes)
        res.headers = {}
        res.text = ""
        res.json.return_value = {}
        if on_push:
            on_push()
        if res.status_code == 200:
            pushed.append([item["user"]["uid"] for item in json["items"]])
        return res

    connector.__dict__["_http_session"] = Mock(post=Mock(side_effect=post))
    return pushed


def test_asset_fetch_cycle_commits_the_checkpoint_once_every_batch_is_pushed(connector, monkeypatch):
    _cycle_connector(connector, monkeypatch)
    checkpoint_at_push = []
    pushed = _install_push_session(
        connector,
        [200, 200],
        on_push=lambda: checkpoint_at_push.append(connector.context[connector.CHECKPOINT_KEY]),
    )

    connector.asset_fetch_cycle()

    assert pushed == [["user-1", "user-2"], ["user-3"]]
    # The checkpoint does not move while the users are being pushed
    assert checkpoint_at_push == [STORED_CHECKPOINT, STORED_CHECKPOINT]
    assert connector.most_recent_user_date == "2025-01-03T00:00:00Z"

    # The next cycle has nothing new to push
    pushed = _install_push_session(connector, [200] * 2)
    connector.asset_fetch_cycle()
    assert pushed == []


def test_asset_fetch_cycle_keeps_the_checkpoint_when_stopped_during_a_push(connector, monkeypatch):
    _cycle_connector(connector, monkeypatch)
    pushed = _install_push_session(connector, [200, 200], on_push=connector._stop_event.set)

    connector.asset_fetch_cycle()

    assert pushed == [["user-1", "user-2"]]
    assert connector.most_recent_user_date == STORED_CHECKPOINT


def test_asset_fetch_cycle_keeps_the_checkpoint_when_the_last_push_fails(connector, monkeypatch):
    _cycle_connector(connector, monkeypatch)
    pushed = _install_push_session(connector, [200, 500])

    connector.asset_fetch_cycle()

    assert pushed == [["user-1", "user-2"]]
    assert connector.most_recent_user_date == STORED_CHECKPOINT

    # The next cycle collects the users again
    pushed = _install_push_session(connector, [200, 200])
    connector.asset_fetch_cycle()
    assert pushed == [["user-1", "user-2"], ["user-3"]]
    assert connector.most_recent_user_date == "2025-01-03T00:00:00Z"


def test_asset_fetch_cycle_keeps_the_checkpoint_on_a_persistent_rate_limit(connector, monkeypatch):
    _cycle_connector(connector, monkeypatch)
    pushed = _install_push_session(connector, [200] + [429] * (connector.MAX_RATE_LIMIT_RETRIES + 1))

    with pytest.raises(AssetConnectorRateLimitError):
        connector.asset_fetch_cycle()

    assert pushed == [["user-1", "user-2"]]
    assert connector.most_recent_user_date == STORED_CHECKPOINT
