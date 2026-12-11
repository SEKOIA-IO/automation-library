from unittest.mock import PropertyMock, patch

import pytest
from pydantic import ValidationError

from microsoft_entra_id_modules.azure_ad.actions import action_base
from microsoft_entra_id_modules.azure_ad.actions.action_base import (
    MicrosoftGraphAction,
    RequiredSingleUserArguments,
    RequiredTwoUserArguments,
    RequiredTwoUserArgumentsV2,
)
from tests.azure_ad.actions.helpers import configured_action


class EchoAction(MicrosoftGraphAction):
    async def run(self, arguments):
        if arguments.get("fail"):
            raise RuntimeError("boom")
        return {"echo": arguments["value"]}


@pytest.fixture
def action() -> EchoAction:
    return configured_action(EchoAction)


@pytest.mark.parametrize(
    "arguments, expected_results, expected_error",
    [
        ({"value": "ok"}, {"echo": "ok"}, None),
        ({"fail": True}, None, "An unexpected error occured"),
    ],
)
def test_execute_runs_the_action_and_sends_the_results(action, arguments, expected_results, expected_error):
    with (
        patch.object(EchoAction, "arguments", new_callable=PropertyMock, return_value=arguments),
        patch.object(EchoAction, "_ensure_data_path_set") as ensure_data_path_set,
        patch.object(EchoAction, "set_task_as_running") as set_task_as_running,
        patch.object(EchoAction, "send_results") as send_results,
        patch.object(action_base, "sentry_sdk") as sentry_sdk,
    ):
        action.execute()

    ensure_data_path_set.assert_called_once_with()
    set_task_as_running.assert_called_once_with()
    send_results.assert_called_once_with()
    assert action._results == expected_results
    if expected_error is None:
        assert action.error_message is None
        sentry_sdk.capture_exception.assert_not_called()
    else:
        assert action.error_message.startswith(expected_error)
        assert "RuntimeError: boom" in action.error_message
        sentry_sdk.capture_exception.assert_called_once_with()


def test_client_authenticates_as_the_application_once(action):
    with patch.object(action_base, "create_graph_client", return_value=("credentials", "client")) as create_client:
        assert action.client == "client"
        assert action.client == "client"

    create_client.assert_called_once_with(
        tenant_id="azefazefazegazetazeytazeyaze",
        client_id="e139c076-122f-4c2e-9d0d-azefazegazeg",
        client_secret="client_secret",
    )


@pytest.mark.parametrize(
    "model, arguments, is_valid",
    [
        (RequiredSingleUserArguments, {"id": "user-id"}, True),
        (RequiredSingleUserArguments, {"userPrincipalName": "user@test.test"}, True),
        (RequiredSingleUserArguments, {}, False),
        (RequiredSingleUserArguments, {"id": "", "userPrincipalName": ""}, False),
        (RequiredTwoUserArguments, {"id": "user-id", "userNewPassword": "password"}, True),
        (RequiredTwoUserArguments, {"id": "user-id"}, False),
        (RequiredTwoUserArguments, {"userNewPassword": "password"}, False),
        (RequiredTwoUserArgumentsV2, {"userPrincipalName": "user@test.test"}, True),
        (RequiredTwoUserArgumentsV2, {"userNewPassword": "password"}, False),
    ],
)
def test_user_arguments_validation(model, arguments, is_valid):
    if is_valid:
        model(**arguments)
    else:
        with pytest.raises(ValidationError):
            model(**arguments)
