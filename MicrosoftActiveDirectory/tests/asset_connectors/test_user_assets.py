from datetime import datetime
from unittest.mock import MagicMock, Mock

import pytest
from ldap3.core.exceptions import LDAPException, LDAPSessionTerminatedByServerError
from ldap3.core.timezone import OffsetTzInfo
from sekoia_automation.asset_connector.models.ocsf.user import AccountTypeId, UserOCSFModel, UserTypeId, UserTypeStr
from sekoia_automation.storage import PersistentJSON

from microsoft_ad.asset_connectors.user_assets import MicrosoftADUserAssetConnector
from microsoft_ad.models.common_models import LDAPUserAttributes


@pytest.fixture
def mock_module():
    module = Mock()
    return module


@pytest.fixture
def connector(tmp_path, mock_module):
    connector = object.__new__(MicrosoftADUserAssetConnector)
    connector.module = mock_module
    connector._configuration = mock_module.configuration
    connector._configuration.basedn = "DC=example,DC=com"
    connector._data_path = tmp_path
    connector.log = Mock()
    connector.error = Mock()
    connector._latest_time = None
    connector._seen_sids = set()
    connector.ldap_client = Mock()
    connector.context = MagicMock()
    return connector


USERS_FILTER = (
    "(|(&(objectCategory=person)(objectClass=user))"
    "(objectClass=msDS-GroupManagedServiceAccount)(objectClass=msDS-ManagedServiceAccount))"
)


def test_user_ldap_query_without_checkpoint(connector):
    connector.context.__enter__().get.return_value = None

    query = connector.user_ldap_query

    assert query == USERS_FILTER


def test_user_ldap_query_with_checkpoint(connector):
    connector.context.__enter__().get.return_value = "20240101120000.0Z"

    query = connector.user_ldap_query

    assert query == f"(&{USERS_FILTER}(whenCreated>=20240101120000.0Z))"


def test_a_checkpoint_saved_before_the_login_mapping_is_ignored(connector):
    previous_context = {
        "most_recent_datetime": "20240101120000.0Z",
        "seen_sids_at_checkpoint": ["S-1-5-21-1"],
        "most_recent_datetime_v2": "20240101120000.0Z",
        "seen_sids_at_checkpoint_v2": ["S-1-5-21-1"],
    }
    connector.context.__enter__().get.side_effect = lambda key, default=None: previous_context.get(key, default)

    assert connector.user_ldap_query == USERS_FILTER
    assert connector.seen_sids_at_checkpoint == set()


def test_update_checkpoint_with_latest_time(connector):
    connector._latest_time = "20240101120000.0Z"

    connector.update_checkpoint()

    cache = connector.context.__enter__()
    cache.__setitem__.assert_any_call("most_recent_datetime_v3", "20240101120000.0Z")
    cache.__setitem__.assert_any_call("seen_sids_at_checkpoint_v3", [])


def test_update_checkpoint_without_latest_time(connector):
    connector._latest_time = None

    connector.update_checkpoint()

    connector.context.__enter__().__setitem__.assert_not_called()


def test_user_metadata_object(connector):
    metadata = connector.user_metadata_object()

    assert metadata.product.name == "Microsoft Active Directory"
    assert metadata.product.version == "N/A"
    assert metadata.version == "1.6.0"


def test_compute_enabling_condition_enabled(connector):
    user_attr = LDAPUserAttributes(userAccountControl=512)

    result = connector.compute_enabling_condition(user_attr)

    assert result is True


def test_compute_enabling_condition_disabled(connector):
    user_attr = LDAPUserAttributes(userAccountControl=514)

    result = connector.compute_enabling_condition(user_attr)

    assert result is False


def test_convert_last_logon_to_timestamp(connector):
    last_logon = datetime(2024, 1, 1, 12, 0, 0, tzinfo=OffsetTzInfo(offset=0, name="UTC"))

    timestamp = connector.convert_last_logon_to_timestamp(last_logon)

    expected_timestamp = str(
        int(datetime(2024, 1, 1, 12, 0, 0, tzinfo=OffsetTzInfo(offset=0, name="UTC")).timestamp())
    )
    assert timestamp == expected_timestamp


def test_enrich_metadata(connector):
    last_logon = datetime(2024, 1, 1, 12, 0, 0, tzinfo=OffsetTzInfo(offset=0, name="UTC"))
    user_attr = LDAPUserAttributes(userAccountControl=512, lastLogon=last_logon, badPwdCount=0, logonCount=10)

    enrichments = connector.enrich_metadata(user_attr)

    assert len(enrichments) == 1
    assert enrichments[0].name == "login"
    assert enrichments[0].value == "infos"
    assert enrichments[0].data.is_enabled is True
    assert enrichments[0].data.number_of_logons == 10


def test_compute_user_type_admin(connector):
    user_attr = LDAPUserAttributes(member_of=["CN=Domain Admins,DC=example,DC=com"])

    user_type, user_type_id = connector.compute_user_type(user_attr)

    assert user_type == UserTypeStr.ADMIN
    assert user_type_id == UserTypeId.ADMIN


def test_compute_user_type_regular_user(connector):
    user_attr = LDAPUserAttributes(member_of=["CN=Users,DC=example,DC=com"])

    user_type, user_type_id = connector.compute_user_type(user_attr)

    assert user_type == UserTypeStr.USER
    assert user_type_id == UserTypeId.USER


@pytest.mark.parametrize(
    "attributes",
    [
        {"sAMAccountName": "hidden$", "member_of": []},
        {"sAMAccountName": None, "userPrincipalName": "compte$@test.ad.recouv", "member_of": []},
    ],
)
def test_compute_user_type_user_named_with_a_dollar(connector, attributes):
    user_attr = LDAPUserAttributes(objectClass=["top", "person", "organizationalPerson", "user"], **attributes)

    assert connector.compute_user_type(user_attr) == (UserTypeStr.USER, UserTypeId.USER)


def test_compute_user_type_admin_named_with_a_dollar(connector):
    user_attr = LDAPUserAttributes(sAMAccountName="hidden$", member_of=["CN=Domain Admins,DC=example,DC=com"])

    assert connector.compute_user_type(user_attr) == (UserTypeStr.ADMIN, UserTypeId.ADMIN)


@pytest.mark.parametrize(
    "object_class",
    ["msDS-GroupManagedServiceAccount", "msDS-ManagedServiceAccount", "msds-groupmanagedserviceaccount"],
)
def test_compute_user_type_managed_service_account(connector, object_class):
    # A managed service account in an admin group stays a service account
    user_attr = LDAPUserAttributes(
        sAMAccountName="svc_web$",
        objectClass=["top", "person", "organizationalPerson", "user", "computer", object_class],
        member_of=["CN=Domain Admins,DC=example,DC=com"],
    )

    assert connector.compute_user_type(user_attr) == (UserTypeStr.SERVICE, UserTypeId.SERVICE)


@pytest.mark.parametrize("user_account_control", [0x800, 0x820, 0x802])
def test_compute_user_type_domain_trust_account(connector, user_account_control):
    # The account of a domain trust is a `person` named with a `$`: it stays a system account
    user_attr = LDAPUserAttributes(
        sAMAccountName="PARTNER$",
        objectClass=["top", "person", "organizationalPerson", "user"],
        userAccountControl=user_account_control,
        member_of=["CN=Domain Admins,DC=example,DC=com"],
    )

    assert connector.compute_user_type(user_attr) == (UserTypeStr.SYSTEM, UserTypeId.SYSTEM)


def test_get_mapped_fields(connector):
    fields = connector.get_mapped_fields()

    assert fields["sAMAccountName"] == "user.name"
    assert fields["objectClass"] == "user.type"
    # The fallback of the full name is fingerprinted too
    assert fields["givenName"] == fields["sn"] == "user.full_name"


def test_a_checkpoint_saved_before_the_service_accounts_is_ignored(tmp_path, connector):
    # Real storage: a checkpoint of the previous version must not hide the accounts it never read
    connector.context = PersistentJSON("context.json", tmp_path)
    with connector.context as cache:
        cache["most_recent_datetime_v2"] = "20240101120000.0Z"
        cache["seen_sids_at_checkpoint_v2"] = ["S-1-5-21-1"]

    assert connector.user_ldap_query == USERS_FILTER
    assert connector.seen_sids_at_checkpoint == set()

    connector._latest_time = "20250101120000.0Z"
    connector.update_checkpoint()

    assert connector.user_ldap_query == f"(&{USERS_FILTER}(whenCreated>=20250101120000.0Z))"


def test_reset_checkpoint(connector):
    cache = {connector.CHECKPOINT_KEY: "20240101120000.0Z", connector.SEEN_SIDS_KEY: ["S-1-5-21-1"], "other": 1}
    connector.context.__enter__.return_value = cache
    connector._latest_time = "20240101120000.0Z"
    connector._seen_sids = {"S-1-5-21-1"}

    connector.reset_checkpoint()

    assert cache == {"other": 1}
    assert connector._latest_time is None
    assert connector._seen_sids == set()


def test_resolve_email_addr_valid(connector):
    assert connector.resolve_email_addr("user@example.com") == "user@example.com"


def test_resolve_email_addr_machine_upn(connector):
    assert connector.resolve_email_addr("compte$@urdom.ad.recouv") is None


def test_resolve_email_addr_none(connector):
    assert connector.resolve_email_addr(None) is None


def test_resolve_email_addr_no_at_sign(connector):
    assert connector.resolve_email_addr("notanemail") is None


def test_get_user_groups(connector):
    user_attr = LDAPUserAttributes(member_of=["CN=Group1,DC=example,DC=com", "CN=Group2,DC=example,DC=com"])

    groups = connector.get_user_groups(user_attr)

    assert len(groups) == 2
    assert groups[0].name == "CN=Group1,DC=example,DC=com"
    assert groups[1].name == "CN=Group2,DC=example,DC=com"


def test_user_ocsf_object(connector):
    user_attr = LDAPUserAttributes(
        givenName="John",
        sn="Doe",
        sAMAccountName="jdoe",
        userPrincipalName="john.doe@example.com",
        objectSid="S-1-5-21-123456",
        objectGUID="guid-123",
        displayName="John Doe",
        mail="john.doe@example.com",
        distinguishedName="CN=John Doe,DC=example,DC=com",
        member_of=["CN=Users,DC=example,DC=com"],
    )

    user_ocsf = connector.user_ocsf_object(user_attr)

    # The login, as the events carry it, not the first and last name
    assert user_ocsf.name == "jdoe"
    assert user_ocsf.full_name == "John Doe"
    assert user_ocsf.display_name == "John Doe"
    assert user_ocsf.uid == "S-1-5-21-123456"
    assert user_ocsf.uid_alt == "guid-123"
    assert user_ocsf.domain == "example.com"
    assert user_ocsf.account.name == "john.doe@example.com"
    assert user_ocsf.account.uid == "S-1-5-21-123456"
    assert user_ocsf.account.type_id == AccountTypeId.LDAP_ACCOUNT
    assert user_ocsf.email_addr == "john.doe@example.com"


def test_user_ocsf_object_sends_the_login_as_name(connector):
    user_attr = LDAPUserAttributes(
        givenName="John",
        sn="Doe",
        displayName="John Doe",
        sAMAccountName="jdoe",
        userPrincipalName="john.doe@example.com",
        objectSid="S-1-5-21-1-2-3-1104",
        distinguishedName="CN=John Doe,OU=Paris,DC=corp,DC=example,DC=com",
    )

    user_ocsf = connector.user_ocsf_object(user_attr)

    assert user_ocsf.name == "jdoe"
    assert user_ocsf.full_name == "John Doe"
    assert user_ocsf.domain == "corp.example.com"


@pytest.mark.parametrize(
    ("distinguished_name", "domain"),
    [
        ("CN=Doe\\, DC=fake,OU=Paris,DC=corp,DC=example,DC=com", "corp.example.com"),
        ("CN=Jane,OU=Team\\\\,DC=corp,DC=example,DC=com", "corp.example.com"),
        ("CN=John Doe,OU=Users", None),
    ],
)
def test_domain_from_dn(connector, distinguished_name, domain):
    assert connector.domain_from_dn(distinguished_name) == domain


def test_user_ocsf_object_without_sid_takes_its_guid_and_no_placeholder(connector):
    user_attr = LDAPUserAttributes(sAMAccountName="jdoe", objectGUID="{2f9c3a1e-0b6d-4c5e-9a7f-1d2e3f4a5b6c}")

    user_ocsf = connector.user_ocsf_object(user_attr)

    assert user_ocsf.uid == "2f9c3a1e-0b6d-4c5e-9a7f-1d2e3f4a5b6c"
    assert user_ocsf.account.uid is None
    assert user_ocsf.full_name is None
    assert user_ocsf.display_name is None
    assert user_ocsf.domain is None


@pytest.mark.parametrize("sam_account_name", ["Guest", "krbtgt"])
def test_user_ocsf_object_without_names_or_upn(connector, sam_account_name):
    # Built-in accounts must not share a placeholder name, or they are merged into one asset
    user_attr = LDAPUserAttributes(sAMAccountName=sam_account_name, objectSid="S-1-5-21-501")

    user_ocsf = connector.user_ocsf_object(user_attr)

    assert user_ocsf.name == sam_account_name
    assert user_ocsf.account.name == sam_account_name


def test_user_ocsf_object_without_names_with_upn(connector):
    user_attr = LDAPUserAttributes(
        sAMAccountName="svc-backup", userPrincipalName="svc-backup@example.com", objectSid="S-1-5-21-1001"
    )

    user_ocsf = connector.user_ocsf_object(user_attr)

    assert user_ocsf.name == "svc-backup"
    assert user_ocsf.account.name == "svc-backup@example.com"


def test_user_ocsf_object_with_upn_only(connector):
    user_attr = LDAPUserAttributes(sAMAccountName=" ", userPrincipalName="jdoe@example.com", objectSid="S-1-5-21-1003")

    user_ocsf = connector.user_ocsf_object(user_attr)

    assert user_ocsf.name == "jdoe@example.com"
    assert user_ocsf.account.name == "jdoe@example.com"


def test_user_ocsf_object_full_name_from_names_without_display_name(connector):
    user_attr = LDAPUserAttributes(
        givenName="John", sn="Doe", displayName=" ", sAMAccountName="jdoe", objectSid="S-1-5-21-1002"
    )

    user_ocsf = connector.user_ocsf_object(user_attr)

    assert user_ocsf.name == "jdoe"
    assert user_ocsf.full_name == "John Doe"
    assert user_ocsf.display_name is None


def test_user_ocsf_object_keeps_inner_spaces_of_names(connector):
    # Without login, the name falls back to the full name built from the first and last name
    user_attr = LDAPUserAttributes(givenName="John ", sn="Doe", objectSid="S-1-5-21-1002")

    assert connector.user_ocsf_object(user_attr).name == "John  Doe"


def test_user_ocsf_object_with_blank_names(connector):
    user_attr = LDAPUserAttributes(
        givenName=" ", sn="", userPrincipalName="  ", sAMAccountName="Guest", objectSid="S-1-5-21-501"
    )

    user_ocsf = connector.user_ocsf_object(user_attr)

    assert user_ocsf.name == "Guest"
    assert user_ocsf.account.name == "Guest"


@pytest.mark.parametrize(
    "attributes",
    [{"objectSid": "S-1-5-21-999"}, {"sAMAccountName": "jdoe"}],
)
def test_user_ocsf_object_refuses_a_user_without_name_or_identifier(connector, attributes):
    with pytest.raises(ValueError):
        connector.user_ocsf_object(LDAPUserAttributes(**attributes))


def test_user_ocsf_object_dollar_user_email_not_set(connector):
    # AD UPN-style mail values (local part ends with '$') must not be stored as email_addr
    user_attr = LDAPUserAttributes(
        sAMAccountName="compte$",
        userPrincipalName="compte$@urdom.ad.recouv",
        mail="compte$@urdom.ad.recouv",
        objectSid="S-1-5-21-999",
        distinguishedName="CN=compte,DC=urdom,DC=ad,DC=recouv",
    )

    user_ocsf = connector.user_ocsf_object(user_attr)

    assert user_ocsf.type_id == UserTypeId.USER
    assert user_ocsf.email_addr is None


def test_map_user_fields(connector):
    user = {
        "attributes": {
            "givenName": "Jane",
            "sn": "Smith",
            "sAMAccountName": "jsmith",
            "userPrincipalName": "jane.smith@example.com",
            "objectSid": "S-1-5-21-654321",
            "objectGUID": "guid-456",
            "displayName": "Jane Smith",
            "mail": "jane.smith@example.com",
            "distinguishedName": "CN=Jane Smith,DC=example,DC=com",
            "member_of": [],
            "whenCreated": datetime(2024, 1, 1, 12, 0, 0),
            "userAccountControl": 512,
            "lastLogon": datetime(2024, 1, 1, 12, 0, 0, tzinfo=OffsetTzInfo(offset=0, name="UTC")),
            "badPwdCount": 0,
            "logonCount": 5,
        }
    }

    user_model = connector.map_user_fields(user)

    assert isinstance(user_model, UserOCSFModel)
    assert user_model.activity_id == 2
    assert user_model.activity_name == "Collect"
    assert user_model.user.name == "jsmith"
    assert user_model.user.full_name == "Jane Smith"
    assert user_model.time == int(datetime(2024, 1, 1, 12, 0, 0).timestamp())


@pytest.mark.parametrize(
    "attributes,user_type,user_type_id",
    [
        (
            {
                "objectClass": [
                    "top",
                    "person",
                    "organizationalPerson",
                    "user",
                    "computer",
                    "msDS-GroupManagedServiceAccount",
                ],
                "objectCategory": "CN=ms-DS-Group-Managed-Service-Account,CN=Schema,CN=Configuration,DC=example,DC=com",
                "sAMAccountName": "svc_web$",
                "userAccountControl": 4096,
            },
            UserTypeStr.SERVICE,
            UserTypeId.SERVICE,
        ),
        (
            {
                "objectClass": ["top", "person", "organizationalPerson", "user"],
                "objectCategory": "CN=Person,CN=Schema,CN=Configuration,DC=example,DC=com",
                "sAMAccountName": "PARTNER$",
                "userAccountControl": 2080,
            },
            UserTypeStr.SYSTEM,
            UserTypeId.SYSTEM,
        ),
        (
            {
                "objectClass": ["top", "person", "organizationalPerson", "user"],
                "objectCategory": "CN=Person,CN=Schema,CN=Configuration,DC=example,DC=com",
                "sAMAccountName": "hidden$",
                "userAccountControl": 512,
            },
            UserTypeStr.USER,
            UserTypeId.USER,
        ),
    ],
)
def test_map_user_fields_types_a_raw_ldap_entry(connector, attributes, user_type, user_type_id):
    # The raw attributes of an ldap3 entry, as the paged search returns them
    entry = {
        "dn": "CN=account,DC=example,DC=com",
        "attributes": {
            **attributes,
            "objectSid": "S-1-5-21-1-2-3-1100",
            "distinguishedName": "CN=account,DC=example,DC=com",
            "whenCreated": datetime(2024, 1, 1, 12, 0, 0, tzinfo=OffsetTzInfo(offset=0, name="UTC")),
        },
    }

    user = connector.map_user_fields(entry).user

    assert (user.type, user.type_id) == (user_type, user_type_id)
    assert user.name == attributes["sAMAccountName"]


def test_get_users_generator(connector):
    mock_entry = {
        "dn": "CN=Test User,DC=example,DC=com",
        "attributes": {"userPrincipalName": "test@example.com", "whenCreated": datetime(2024, 1, 1, 12, 0, 0)},
    }

    connector.ldap_client.extend.standard.paged_search.return_value = iter([mock_entry])

    users = list(connector.get_users_generator())

    assert len(users) == 1
    assert users[0]["dn"] == "CN=Test User,DC=example,DC=com"
    assert connector._latest_time == "20240101120000.0Z"


def test_get_users_generator_skips_search_references(connector):
    user = {
        "type": "searchResEntry",
        "dn": "CN=Test User,DC=example,DC=com",
        "attributes": {"userPrincipalName": "test@example.com", "whenCreated": datetime(2024, 1, 1, 12, 0, 0)},
    }
    references = [
        {"type": "searchResRef", "uri": [f"ldap://{partition}.example.com/DC={partition},DC=example,DC=com"]}
        for partition in ("DomainDnsZones", "ForestDnsZones")
    ]
    connector.ldap_client.extend.standard.paged_search.return_value = iter([references[0], user, references[1]])

    users = list(connector.get_users_generator())

    assert [entry["dn"] for entry in users] == ["CN=Test User,DC=example,DC=com"]


def test_get_assets(connector):
    mock_user = {
        "dn": "CN=Asset User,DC=example,DC=com",
        "attributes": {
            "firstName": "Asset",
            "lastName": "User",
            "userPrincipalName": "asset@example.com",
            "objectSid": "S-1-5-21-111",
            "whenCreated": datetime(2024, 1, 1, 12, 0, 0),
            "userAccountControl": 512,
        },
    }

    connector.get_users_generator = Mock(return_value=iter([mock_user]))

    assets = list(connector.get_assets())

    assert len(assets) == 1
    assert isinstance(assets[0], UserOCSFModel)


def test_get_assets_refuses_an_invalid_base_dn(connector):
    connector._configuration.basedn = "EXAMPLE.CORP"
    connector.get_users_generator = Mock()

    assert list(connector.get_assets()) == []

    connector.get_users_generator.assert_not_called()
    connector.log.assert_called_once_with(
        "The base DN 'EXAMPLE.CORP' is not a valid distinguished name: "
        "use 'DC=EXAMPLE,DC=CORP' for the domain EXAMPLE.CORP",
        level="critical",
    )


def test_get_assets_handles_exception(connector):
    mock_user = {"dn": "CN=Invalid User,DC=example,DC=com", "attributes": {}}

    connector.get_users_generator = Mock(return_value=iter([mock_user]))

    assets = list(connector.get_assets())

    assert len(assets) == 0
    assert connector.skipped_users == 1


@pytest.fixture
def mock_entry():
    return {"dn": "CN=User1,DC=example,DC=com", "attributes": {"userPrincipalName": "user1@example.com"}}


def test_entries_reconnects_on_ldap_exception_and_succeeds(connector, mock_entry):
    """On LDAPException at attempt 0, should reconnect and yield entries on retry."""
    connector._reset_ldap_connection = Mock()
    connector.context.__enter__().get.return_value = None

    call_count = 0

    def paged_search_side_effect(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise LDAPSessionTerminatedByServerError("session terminated by server")
        return iter([mock_entry])

    connector.ldap_client.extend.standard.paged_search.side_effect = paged_search_side_effect

    entries = list(connector._entries())

    assert entries == [mock_entry]
    connector._reset_ldap_connection.assert_called_once()
    connector.log.assert_any_call("LDAP error, reconnecting... (session terminated by server)", level="warning")


def test_entries_raises_on_second_ldap_exception(connector):
    """If both attempts fail with LDAPException, the exception should propagate."""
    connector._reset_ldap_connection = Mock()
    connector.context.__enter__().get.return_value = None

    connector.ldap_client.extend.standard.paged_search.side_effect = LDAPException("persistent error")

    with pytest.raises(LDAPException, match="persistent error"):
        list(connector._entries())

    assert connector._reset_ldap_connection.call_count == 1


def test_entries_succeeds_without_error(connector, mock_entry):
    """Normal path: no exception, all entries yielded."""
    connector.context.__enter__().get.return_value = None

    connector.ldap_client.extend.standard.paged_search.return_value = iter([mock_entry])

    entries = list(connector._entries())

    assert entries == [mock_entry]


def test_entries_deduplicates_by_dn(connector):
    """Duplicate DNs across pages should only be yielded once."""
    connector.context.__enter__().get.return_value = None

    entry = {"dn": "CN=User1,DC=example,DC=com", "attributes": {}}
    connector.ldap_client.extend.standard.paged_search.return_value = iter([entry, entry])

    entries = list(connector._entries())

    assert len(entries) == 1
