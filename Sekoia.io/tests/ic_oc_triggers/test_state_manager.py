import io
import json
from unittest.mock import MagicMock, patch

import botocore.exceptions
import pytest

from sekoiaio.triggers.helpers.state_manager import AlertStateManager

STATE = {"alerts": {"a1": {"alert_uuid": "a1"}}, "metadata": {"version": AlertStateManager.VERSION}}


def _s3_error(status: int, code: str) -> OSError:
    error = OSError("unable to access the key")
    error.__cause__ = botocore.exceptions.ClientError(
        {"Error": {"Code": code}, "ResponseMetadata": {"HTTPStatusCode": status}}, "GetObject"
    )
    return error


def _path(*results):
    """A state path whose open() returns the given states or raises the given errors, in order."""
    path = MagicMock()
    path.open.side_effect = [
        result if isinstance(result, Exception) else io.StringIO(json.dumps(result)) for result in results
    ]
    return path


@pytest.fixture(autouse=True)
def no_retry_sleep():
    with patch.object(AlertStateManager._load_state_from_s3.retry, "sleep"):
        yield


def test_load_retries_on_unavailable_storage():
    manager = AlertStateManager(_path(_s3_error(503, "ServiceUnavailable"), STATE))

    assert manager.get_alert_state("a1") == {"alert_uuid": "a1"}


def test_load_missing_file_starts_empty():
    manager = AlertStateManager(_path(_s3_error(404, "NoSuchKey")))

    assert manager.get_all_alerts() == {}


def test_reload_keeps_state_in_memory_when_storage_stays_unavailable():
    path = _path(STATE)
    manager = AlertStateManager(path)
    path.open.side_effect = _s3_error(503, "ServiceUnavailable")

    with patch("tenacity.stop.stop_after_delay.__call__", return_value=True):
        manager.reload_state()

    assert manager.get_alert_state("a1") == {"alert_uuid": "a1"}
