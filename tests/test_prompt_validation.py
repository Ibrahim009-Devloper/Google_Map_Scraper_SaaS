"""Unit and API tests for prompt & location validation."""

from fastapi.testclient import TestClient

from agent.planner import has_explicit_location, validate_search_prompt
from backend.main import app


def test_missing_location_is_rejected():
    ok, code, msg = validate_search_prompt("Plumbers")
    assert ok is False
    assert code == "MISSING_LOCATION"
    assert "location" in msg.lower()

    ok2, code2, _ = validate_search_prompt("Dentist 50 leads with email")
    assert ok2 is False
    assert code2 == "MISSING_LOCATION"


def test_gibberish_and_empty_prompts_are_rejected():
    for bad in ("", "hi", "123456", "???", "asdfghjkl", "qwertyuiop"):
        ok, code, _ = validate_search_prompt(bad)
        assert ok is False
        assert code == "INVALID_PROMPT"


def test_valid_prompts_with_locations_pass():
    valid_prompts = [
        "Plumbers in Miami, FL",
        "Dentist Austin, TX",
        "Restaurants in Dhaka",
        "Coffee shops near Brooklyn",
        "Wealth Management Firms in Little Rock, Arkansas 100 leads",
        "Clinics in Bangladesh",
        "Hotels in Dubai",
    ]
    for p in valid_prompts:
        assert has_explicit_location(p) is True
        ok, code, msg = validate_search_prompt(p)
        assert ok is True
        assert code is None
        assert msg is None


def test_api_scrape_start_rejects_missing_location():
    client = TestClient(app)
    resp = client.post(
        "/api/scrape/start",
        json={"prompt": "Dentist 20 leads", "target_leads": 20},
        headers={"X-Device-Fingerprint": "test_loc_guard_1"},
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["code"] == "MISSING_LOCATION"
    assert "location" in detail["message"].lower()
