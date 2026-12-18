from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

from microsoft_entra_id_modules.azure_ad import account_validator
from microsoft_entra_id_modules.azure_ad.account_validator import AzureADAccountValidator
from microsoft_entra_id_modules.azure_ad.module import AzureADModule

PER_USER_CHECKS = ["_check_user_member_of", "_check_user_admin_roles", "_check_user_auth_methods"]


@pytest.fixture
def validator(symphony_storage) -> AzureADAccountValidator:
    module = AzureADModule()
    module.configuration = {
        "tenant_id": "fake_tenant_id",
        "client_id": "fake_client_id",
        "client_secret": "fake_client_secret",
    }

    validator = AzureADAccountValidator(module=module, data_path=symphony_storage)
    validator.error = Mock()
    return validator


@pytest.fixture
def graph_client(validator) -> MagicMock:
    """Mock of the Microsoft Graph client behind the GraphApi wrapper of the validator."""
    graph_api = MagicMock(name="GraphApi")
    validator._client = graph_api
    return graph_api.client


def mock_checks(validator: AzureADAccountValidator, user_id: str | None = "user-id-1", **failures: Exception) -> None:
    validator._check_list_users = AsyncMock(return_value=user_id)
    for name in PER_USER_CHECKS:
        setattr(validator, name, AsyncMock(side_effect=failures.get(name)))


def test_client_is_built_once_from_the_module_configuration(validator):
    with patch.object(account_validator, "GraphApi") as graph_api_class:
        assert validator.client is graph_api_class.return_value
        assert validator.client is graph_api_class.return_value

    graph_api_class.assert_called_once_with(
        tenant_id="fake_tenant_id", client_id="fake_client_id", client_secret="fake_client_secret"
    )


@pytest.mark.parametrize(
    "users, expected_user_id",
    [
        (MagicMock(value=[MagicMock(id="user-id-1"), MagicMock(id="user-id-2")]), "user-id-1"),
        (MagicMock(value=[]), None),
        (None, None),
    ],
)
@pytest.mark.asyncio
async def test_check_list_users_returns_the_first_user(validator, graph_client, users, expected_user_id):
    graph_client.users.get = AsyncMock(return_value=users)

    assert await validator._check_list_users() == expected_user_id
    query_parameters = graph_client.users.get.call_args.kwargs["request_configuration"].query_parameters
    assert query_parameters.select == ["id", "signInActivity"]
    assert query_parameters.top == 1


@pytest.mark.parametrize(
    "check, request_path",
    [
        ("_check_user_member_of", ["member_of"]),
        ("_check_user_admin_roles", ["transitive_member_of", "graph_directory_role"]),
        ("_check_user_auth_methods", ["authentication", "methods"]),
    ],
)
@pytest.mark.asyncio
async def test_per_user_checks_query_the_user(validator, graph_client, check, request_path):
    request_builder = graph_client.users.by_user_id.return_value
    for attribute in request_path:
        request_builder = getattr(request_builder, attribute)
    request_builder.get = AsyncMock()

    await getattr(validator, check)("user-id-1")

    graph_client.users.by_user_id.assert_called_once_with("user-id-1")
    request_builder.get.assert_awaited_once_with()


@pytest.mark.parametrize("all_passed", [True, False])
def test_validate_runs_the_checks_in_an_event_loop(validator, all_passed, without_event_loop):
    """No event loop is running when the SDK calls validate() (Python 3.14 no longer creates one implicitly)."""
    validator._run_all_checks = AsyncMock(return_value=all_passed)

    assert validator.validate() is all_passed
    validator.error.assert_not_called()


def test_validate_reports_a_connection_error(validator, without_event_loop):
    validator._run_all_checks = AsyncMock(side_effect=Exception("Connection failed"))

    assert validator.validate() is False
    validator.error.assert_called_once_with("Impossible to connect to the Azure AD tenant: Connection failed")


@pytest.mark.parametrize("user_id", ["user-id-1", "specific-user-id"])
@pytest.mark.asyncio
async def test_run_all_checks_all_pass(validator, user_id):
    mock_checks(validator, user_id=user_id)

    assert await validator._run_all_checks() is True
    validator.error.assert_not_called()
    for name in PER_USER_CHECKS:
        getattr(validator, name).assert_awaited_once_with(user_id)


@pytest.mark.asyncio
async def test_run_all_checks_list_users_fails(validator):
    mock_checks(validator)
    validator._check_list_users.side_effect = Exception("Insufficient privileges")

    assert await validator._run_all_checks() is False
    validator.error.assert_called_once()
    error_message = validator.error.call_args.args[0]
    for expected in ("User.Read.All", "AuditLog.Read.All", "Insufficient privileges"):
        assert expected in error_message
    for name in PER_USER_CHECKS:
        getattr(validator, name).assert_not_called()


@pytest.mark.asyncio
async def test_run_all_checks_no_users_in_tenant(validator):
    mock_checks(validator, user_id=None)

    assert await validator._run_all_checks() is True
    validator.error.assert_not_called()
    for name in PER_USER_CHECKS:
        getattr(validator, name).assert_not_called()


@pytest.mark.parametrize(
    "failures, expected_messages",
    [
        ({"_check_user_member_of": Exception("Access denied")}, ["Directory.Read.All", "Access denied"]),
        ({"_check_user_admin_roles": Exception("Forbidden")}, ["Directory.Read.All", "Forbidden"]),
        ({"_check_user_auth_methods": Exception("missing")}, ["UserAuthenticationMethod.Read.All", "missing"]),
        ({name: Exception("Unauthorized") for name in PER_USER_CHECKS}, ["Unauthorized"] * 3),
    ],
)
@pytest.mark.asyncio
async def test_run_all_checks_reports_each_failing_check(validator, failures, expected_messages):
    mock_checks(validator, **failures)

    assert await validator._run_all_checks() is False
    assert validator.error.call_count == len(failures)
    error_messages = " ".join(call.args[0] for call in validator.error.call_args_list)
    for expected in expected_messages:
        assert expected in error_messages


@pytest.mark.parametrize(
    "checks_error, close_error",
    [
        (None, None),
        (None, RuntimeError("cleanup failed")),
        (RuntimeError("boom"), None),
        (RuntimeError("boom"), RuntimeError("cleanup failed")),
    ],
)
@pytest.mark.asyncio
async def test_run_all_checks_closes_the_graph_client(validator, checks_error, close_error):
    """The Graph client is closed and forgotten once the checks are done, and a failed close hides nothing."""
    graph_api = Mock(close=AsyncMock(side_effect=close_error))
    validator._client = graph_api
    validator._run_checks = AsyncMock(return_value=True, side_effect=checks_error)

    if checks_error:
        with pytest.raises(RuntimeError, match="boom"):
            await validator._run_all_checks()
    else:
        assert await validator._run_all_checks() is True

    graph_api.close.assert_awaited_once_with()
    assert validator._client is None
