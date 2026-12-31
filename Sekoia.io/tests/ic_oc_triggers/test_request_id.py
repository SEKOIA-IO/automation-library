from unittest.mock import patch

import pytest
import requests_mock

from sekoiaio.triggers.alerts import (
    AlertCommentCreatedTrigger,
    AlertCreatedTrigger,
    AlertStatusChangedTrigger,
    AlertUpdatedTrigger,
    SecurityAlertsTrigger,
)
from sekoiaio.triggers.cases import (
    CaseAlertsUpdatedTrigger,
    CaseCommentCreatedTrigger,
    CaseCreatedTrigger,
    CaseUpdatedTrigger,
)


@pytest.mark.parametrize("has_uuid", [True, False])
@pytest.mark.parametrize(
    ("trigger_class", "notification_fixture"),
    [
        (SecurityAlertsTrigger, "samplenotif_alert_created"),
        (AlertCreatedTrigger, "samplenotif_alert_created"),
        (AlertUpdatedTrigger, "samplenotif_alert_updated"),
        (AlertStatusChangedTrigger, "samplenotif_alert_status_changed"),
        (AlertCommentCreatedTrigger, "samplenotif_alert_comment_created"),
        (CaseCreatedTrigger, "samplenotif_case_created"),
        (CaseUpdatedTrigger, "samplenotif_case_updated"),
        (CaseAlertsUpdatedTrigger, "samplenotif_case_has_updated_alerts"),
        (CaseCommentCreatedTrigger, "samplenotif_case_comment_created"),
    ],
)
def test_event_is_identified_by_its_notification(
    trigger_class,
    notification_fixture,
    has_uuid,
    request,
    module_configuration,
    symphony_storage,
    sample_sicalertapi,
    sample_siccaseapi,
):
    notification = request.getfixturevalue(notification_fixture)
    notification_uuid = notification["metadata"]["uuid"]
    if not has_uuid:
        del notification["metadata"]["uuid"]
    trigger = trigger_class()
    trigger.configuration = {}
    trigger._data_path = symphony_storage
    trigger.module.configuration = module_configuration

    # `autospec` checks that the installed SDK accepts the arguments
    with (
        requests_mock.Mocker() as mock,
        patch.object(trigger_class, "send_event", autospec=True) as send_event,
    ):
        is_alert = notification["type"].startswith("alert")
        mock.get(requests_mock.ANY, json=sample_sicalertapi if is_alert else sample_siccaseapi)
        trigger.handle_event(notification)

    send_event.assert_called_once()
    assert send_event.call_args.kwargs["request_id"] == (notification_uuid if has_uuid else None)
