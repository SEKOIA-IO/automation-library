import pytest
from pydantic import ValidationError

from sekoiaio.operation_center.get_sol_results import GetSOLResults

BASE_URL = "https://app.sekoia.fake/"
API_KEY = "fake_api_key"
SHORT_ID = "ALEhcq5cVfVZ"
ALERT_UUID = "781b21f0-4961-450e-b7ed-80e66b04ac87"
ALERT_URL = f"{BASE_URL}api/v1/sic/alerts/{ALERT_UUID}"
RESULTS_URL = f"{BASE_URL}api/v1/notebooks/sol_detection/{SHORT_ID}/results"

FIELDS = [{"name": "user.name", "type": "string"}, {"name": "count", "type": "int"}]


def make_rows(count: int) -> list[dict]:
    return [{"user.name": f"user-{i}", "count": i} for i in range(count)]


def make_action() -> GetSOLResults:
    action = GetSOLResults()
    action.module.configuration = {"base_url": BASE_URL, "api_key": API_KEY}
    return action


def test_get_sol_results_by_short_id(requests_mock):
    rows = make_rows(2)
    requests_mock.get(RESULTS_URL, json={"total": 2, "fields": FIELDS, "items": rows, "all_results_deleted": False})

    results = make_action().run({"uuid": SHORT_ID})

    assert results == {
        "total": 2,
        "fields": FIELDS,
        "items": rows,
        "all_results_deleted": False,
        "has_more": False,
    }
    assert requests_mock.call_count == 1
    request = requests_mock.request_history[0]
    assert request.qs == {"limit": ["100"], "offset": ["0"]}
    assert request.headers["Authorization"] == f"Bearer {API_KEY}"


def test_get_sol_results_by_uuid_resolves_short_id(requests_mock):
    requests_mock.get(ALERT_URL, json={"uuid": ALERT_UUID, "short_id": SHORT_ID})
    requests_mock.get(RESULTS_URL, json={"total": 1, "fields": FIELDS, "items": make_rows(1)})

    results = make_action().run({"uuid": ALERT_UUID})

    assert results is not None
    assert results["total"] == 1
    assert [r.url.split("?")[0] for r in requests_mock.request_history] == [ALERT_URL, RESULTS_URL]


def test_get_sol_results_paginates(requests_mock):
    requests_mock.get(RESULTS_URL, json={"total": 25, "fields": FIELDS, "items": make_rows(10)})

    results = make_action().run({"uuid": SHORT_ID, "limit": 10, "offset": 10})

    assert results is not None
    assert results["has_more"] is True
    assert requests_mock.request_history[0].qs == {"limit": ["10"], "offset": ["10"]}


def test_get_sol_results_last_page(requests_mock):
    requests_mock.get(RESULTS_URL, json={"total": 25, "fields": FIELDS, "items": make_rows(5)})

    results = make_action().run({"uuid": SHORT_ID, "limit": 10, "offset": 20})

    assert results is not None
    assert results["has_more"] is False


def test_get_sol_results_unset_pagination_uses_defaults(requests_mock):
    requests_mock.get(RESULTS_URL, json={"total": 0, "fields": [], "items": []})

    make_action().run({"uuid": SHORT_ID, "limit": None, "offset": ""})

    assert requests_mock.request_history[0].qs == {"limit": ["100"], "offset": ["0"]}


def test_get_sol_results_all_results_deleted(requests_mock):
    requests_mock.get(RESULTS_URL, json={"total": 0, "fields": [], "items": [], "all_results_deleted": True})

    results = make_action().run({"uuid": SHORT_ID})

    assert results == {
        "total": 0,
        "fields": [],
        "items": [],
        "all_results_deleted": True,
        "has_more": False,
    }


def test_get_sol_results_alert_not_found(requests_mock):
    requests_mock.get(ALERT_URL, status_code=404, text="Not found")

    action = make_action()
    results = action.run({"uuid": ALERT_UUID})

    assert results is None
    assert action.error_message == f"Unable to retrieve the alert {ALERT_UUID}: HTTP 404"
    assert any(log["level"] == "error" for log in action.logs)
    assert requests_mock.call_count == 1


def test_get_sol_results_results_not_found(requests_mock):
    requests_mock.get(RESULTS_URL, status_code=404, text="Not found")

    action = make_action()
    results = action.run({"uuid": SHORT_ID})

    assert results is None
    assert action.error_message == f"Unable to retrieve the results of the alert {SHORT_ID}: HTTP 404"


def test_get_sol_results_keeps_last_response_after_retries(requests_mock):
    requests_mock.get(RESULTS_URL, json={"total": 0, "fields": [], "items": []})

    action = make_action()
    action.run({"uuid": SHORT_ID})

    assert action.http_session.adapters["https://"].max_retries.raise_on_status is False


@pytest.mark.parametrize(
    "arguments",
    [
        {"uuid": ""},
        {"uuid": "   "},
        {"uuid": "not-an-alert"},
        {"uuid": SHORT_ID, "limit": 0},
        {"uuid": SHORT_ID, "limit": 1001},
        {"uuid": SHORT_ID, "offset": -1},
    ],
)
def test_get_sol_results_invalid_arguments(requests_mock, arguments):
    with pytest.raises(ValidationError):
        make_action().run(arguments)

    assert requests_mock.call_count == 0
