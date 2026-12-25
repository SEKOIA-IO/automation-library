import re

import pytest
import requests

from darkeye_modules.action_darkeye_search import DarkEyeSearchDomainAction, DarkEyeSearchEmailAction
from darkeye_modules.client import BREACH_HOUSE_URL, HIBR_URL, DarkEyeClient

HIBR_KEY = "hibr-test-key"
BH_KEY = "bh-test-key"


def empty_bh():
    return {"ransomware": [], "breaches": [], "leads": [], "stealers": []}


def make_action(cls, hibr=HIBR_KEY, bh=BH_KEY):
    action = cls()
    configuration = {}
    if hibr is not None:
        configuration["hibr_api_key"] = hibr
    if bh is not None:
        configuration["breach_house_api_key"] = bh
    action.module.configuration = configuration
    return action


def test_search_domain_merges_both_products(requests_mock):
    requests_mock.get(
        f"{HIBR_URL}/domain/example.com",
        json={
            "sources": [
                {
                    "id_source": "1",
                    "post_title": "Example Corp",
                    "website": "example.com",
                    "group_name": "akira",
                    "country": "US",
                    "discovered": "2026-11-01 10:00:00",
                    "leak_type": "ransomware_leak",
                },
                {"id_source": "2", "name": "Example breach", "leak_type": "traditional_breach"},
                {"id_source": "3", "name": "Example paste", "leak_type": "paste"},
            ],
            "has_next": False,
        },
    )
    bh = empty_bh()
    bh["stealers"] = {
        "total": 2,
        "results": [
            {"id": "s1", "name": "Logs", "website": "https://vpn.example.com/login"},
            {"id": "s2", "name": "Other", "website": "https://notexample.com"},
        ],
    }
    requests_mock.get(BREACH_HOUSE_URL, json=bh)

    action = make_action(DarkEyeSearchDomainAction)
    result = action.run({"domain": " Example.COM. "})

    assert action.error_message is None
    assert result["query"] == "example.com"
    assert result["type"] == "domain"
    assert result["products"] == ["HaveIBeenRansom", "Breach House"]
    assert result["errors"] == []
    assert result["total"] == 4
    assert [(r["product"], r["category"], r["id"]) for r in result["records"]] == [
        ("HaveIBeenRansom", "ransomware", "1"),
        ("HaveIBeenRansom", "breach", "2"),
        ("HaveIBeenRansom", "leak", "3"),
        ("Breach House", "stealer", "s1"),
    ]
    first = result["records"][0]
    assert first["provider"] == "DarkEye"
    assert first["group"] == "akira"
    assert first["discovered"] == "2026-11-01"
    assert result["truncated"] is False

    hibr_request, bh_request = requests_mock.request_history
    assert hibr_request.headers["Authorization"] == f"Bearer {HIBR_KEY}"
    assert bh_request.headers["Authorization"] == f"Bearer {BH_KEY}"
    assert bh_request.qs == {"q": ["example.com"], "limit": ["25"]}


def test_search_email_filters_breach_house_by_exact_address(requests_mock):
    requests_mock.get(f"{HIBR_URL}/email/bob%40example.com", json={"results": [], "pagination": {"has_next": False}})
    bh = empty_bh()
    bh["breaches"] = [
        {"id": "b1", "name": "Dump", "description": "contains bob@example.com and others"},
        {"id": "b2", "name": "Dump 2", "description": "contains xbob@example.com"},
        {"id": "b3", "name": "Dump 3", "description": "contains bob@example.com.au"},
    ]
    requests_mock.get(BREACH_HOUSE_URL, json=bh)

    action = make_action(DarkEyeSearchEmailAction)
    result = action.run({"email": "Bob@Example.com"})

    assert result["query"] == "bob@example.com"
    assert [r["id"] for r in result["records"]] == ["b1"]
    assert result["records"][0]["category"] == "breach"


def test_hibr_pagination_and_max_records(requests_mock):
    def page(start, has_next):
        return {
            "sources": [{"id_source": str(i), "name": f"n{i}"} for i in range(start, start + 3)],
            "has_next": has_next,
        }

    requests_mock.get(f"{HIBR_URL}/domain/example.com", json=page(0, True))
    requests_mock.get(f"{HIBR_URL}/domain/example.com/2", json=page(3, True))

    action = make_action(DarkEyeSearchDomainAction, bh=None)
    result = action.run({"domain": "example.com", "max_records": 4})

    assert result["products"] == ["HaveIBeenRansom"]
    assert [r["id"] for r in result["records"]] == ["0", "1", "2", "3"]
    assert result["truncated"] is True
    assert requests_mock.call_count == 2


def test_only_configured_products_are_called(requests_mock):
    requests_mock.get(BREACH_HOUSE_URL, json=empty_bh())

    action = make_action(DarkEyeSearchDomainAction, hibr="  ", bh=BH_KEY)
    result = action.run({"domain": "example.com"})

    assert result["products"] == ["Breach House"]
    assert requests_mock.call_count == 1
    assert requests_mock.request_history[0].url.startswith(BREACH_HOUSE_URL)


def test_no_key_configured(requests_mock):
    action = make_action(DarkEyeSearchDomainAction, hibr=None, bh=None)
    assert action.run({"domain": "example.com"}) is None
    assert "at least one API key" in action.error_message
    assert requests_mock.call_count == 0


@pytest.mark.parametrize("value", ["not a domain", "10.0.0.1", "", None])
def test_invalid_domain(requests_mock, value):
    action = make_action(DarkEyeSearchDomainAction)
    assert action.run({"domain": value}) is None
    assert action.error_message.startswith("Invalid domain")
    assert requests_mock.call_count == 0


@pytest.mark.parametrize("value", ["bob", "bob@", "bob @example.com", "bob@localhost"])
def test_invalid_email(requests_mock, value):
    action = make_action(DarkEyeSearchEmailAction)
    assert action.run({"email": value}) is None
    assert action.error_message.startswith("Invalid email")
    assert requests_mock.call_count == 0


@pytest.mark.parametrize("value", [0, 501, "10", True])
def test_invalid_max_records(requests_mock, value):
    action = make_action(DarkEyeSearchDomainAction)
    assert action.run({"domain": "example.com", "max_records": value}) is None
    assert "max_records" in action.error_message
    assert requests_mock.call_count == 0


def test_one_product_fails_the_other_answers(requests_mock):
    requests_mock.get(f"{HIBR_URL}/domain/example.com", status_code=401)
    requests_mock.get(BREACH_HOUSE_URL, json=empty_bh())

    action = make_action(DarkEyeSearchDomainAction)
    result = action.run({"domain": "example.com"})

    assert action.error_message is None
    assert result["products"] == ["Breach House"]
    assert result["errors"] == [{"product": "HaveIBeenRansom", "error": "HTTP 401 (check the API key and plan)"}]


@pytest.mark.parametrize(
    "hibr_response",
    [
        {"status_code": 429},
        {"status_code": 500},
        {"status_code": 302, "headers": {"Location": "https://elsewhere.example"}},
        {"text": "not json"},
        {"json": {"success": False, "error": "quota"}},
        {"json": {"sources": "oops", "has_next": False}},
        {"json": {"sources": [], "has_next": "no"}},
        {"json": {"sources": [{"leak_type": "paste"}], "has_next": False}},
        {"exc": requests.exceptions.ConnectTimeout},
    ],
)
def test_all_products_fail(requests_mock, hibr_response):
    requests_mock.get(f"{HIBR_URL}/domain/example.com", **hibr_response)

    action = make_action(DarkEyeSearchDomainAction, bh=None)
    assert action.run({"domain": "example.com"}) is None
    assert action.error_message.startswith("Every configured DarkEye product failed: HaveIBeenRansom: ")
    assert HIBR_KEY not in action.error_message


def test_breach_house_unexpected_shape(requests_mock):
    requests_mock.get(BREACH_HOUSE_URL, json={"ransomware": []})
    client = DarkEyeClient(breach_house_api_key=BH_KEY)
    result = client.search("example.com", "domain")
    assert result.products == []
    assert result.errors == [("Breach House", "unexpected response")]


def test_breach_house_truncation_and_title_match(requests_mock):
    bh = empty_bh()
    bh["ransomware"] = [{"id": f"r{i}", "post_title": f"example.com leak {i}"} for i in range(25)]
    requests_mock.get(BREACH_HOUSE_URL, json=bh)
    client = DarkEyeClient(breach_house_api_key=BH_KEY)
    result = client.search("example.com", "domain")
    assert len(result.records) == 25
    assert result.truncated is True


def test_record_text_is_cleaned(requests_mock):
    requests_mock.get(
        f"{HIBR_URL}/domain/example.com",
        json={"sources": [{"id_source": 7, "post_title": "Line\none\x00​", "country": ["x"]}], "has_next": False},
    )
    client = DarkEyeClient(hibr_api_key=HIBR_KEY)
    record = client.search("example.com", "domain").records[0]
    assert record["id"] == "7"
    assert record["title"] == "Line one"
    assert record["country"] == ""


def test_key_with_control_characters_is_ignored():
    client = DarkEyeClient(hibr_api_key="abc\ndef", breach_house_api_key=BH_KEY)
    assert client.configured_products == ["Breach House"]


def test_unsupported_kind():
    with pytest.raises(ValueError, match=re.escape("unsupported kind: ip")):
        DarkEyeClient(hibr_api_key=HIBR_KEY).search("1.1.1.1", "ip")
