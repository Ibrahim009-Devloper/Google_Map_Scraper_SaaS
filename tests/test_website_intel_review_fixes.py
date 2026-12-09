import math
import threading
import httpx
from backend import temp_store
from agent.schemas import (
    ActionPlan,
    EnrichmentConfig,
    FilterConfig,
    LeadItem,
    SubLocation,
    WebsiteIntelligencePlan,
)
from agent.planner import create_offline_fallback_plan, validate_search_prompt
from agent.website_intel.signals import extract_universal_signals
from agent.website_intel.llm_router import BatchSiteInput, FreeLLMRouter, _extract_json_array, _parse_confidence
from agent.website_intel.engine import WebsiteIntelEngine
from agent.website_intel.domain_cache import compute_query_hash, get_cached_verdict
from agent.website_intel.batch_queue import Layer3BatchQueue, Layer3PendingJobItem
from agent.pipeline import run_pipeline


def test_c1_authenticated_daily_quota_excludes_bonus_leads(tmp_path, monkeypatch):
    db_file = tmp_path / "quota_auth.db"
    monkeypatch.setattr(temp_store, "TEMP_DB_PATH", db_file)
    temp_store.init_db_sync()

    raw_leads = [
        LeadItem(place_id="down1", name="Down 1", category="Restaurant", phone="+442070000101", website_status="Has Own Website", website_url="https://down1.co.uk", lat=51.507, lon=-0.127),
        LeadItem(place_id="match1", name="Match 1", category="Restaurant", phone="+442070000102", website_status="Has Own Website", website_url="https://match1.co.uk", lat=51.507, lon=-0.127),
    ]
    html_map = {
        "https://down1.co.uk": (None, {}),
        "https://match1.co.uk": ('<html><body><a href="https://deliveroo.co.uk/menu/m1">Deliveroo</a></body></html>', {}),
    }
    monkeypatch.setattr("agent.pipeline.search_gmaps_sublocation", lambda **kw: kw["on_page_leads"](raw_leads))
    monkeypatch.setattr("agent.website_verifier.verify_missing_websites_concurrently", lambda *a, **kw: None)
    monkeypatch.setattr("agent.web_enricher.fetch_html_with_headers", lambda url, timeout=3.5: html_map.get(url.rstrip("/"), (None, {})))

    plan = ActionPlan(
        user_prompt="Restaurants in London with online food delivery",
        keywords=["Restaurant"],
        country_code="gb",
        target_leads=1,
        sub_locations=[SubLocation(area_name="Central London, UK", lat=51.5074, lon=-0.1278, radius=3500.0)],
        filters=FilterConfig(website_requirement="has_real_website"),
        enrichment=EnrichmentConfig(enabled=True, extract_emails=False, extract_socials=False, detect_cms=True),
        website_intelligence=WebsiteIntelligencePlan(enabled=True, signals_required={"has_online_order": True}),
    )
    run_pipeline(plan, job_id="job_auth_q1", session_owner="uid_auth_1", is_authenticated=True, export_files=False)
    usage = temp_store.get_owner_usage_today_sync("uid_auth_1")
    assert usage["total_leads_scraped"] == 1  # Only 1 matched lead counts, NOT the down1 Bonus lead!


def test_c2_directory_and_unevaluated_leads_never_count_as_matched(tmp_path, monkeypatch):
    db_file = tmp_path / "dir_test.db"
    monkeypatch.setattr(temp_store, "TEMP_DB_PATH", db_file)
    temp_store.init_db_sync()

    raw_leads = [
        LeadItem(place_id="dir1", name="Yelp Listing", category="Restaurant", phone="+442070000201", website_status="Has Own Website", website_url="https://yelp.com/biz/test", lat=51.507, lon=-0.127),
        LeadItem(place_id="ok1", name="Real Delivery", category="Restaurant", phone="+442070000202", website_status="Has Own Website", website_url="https://realdelivery.co.uk", lat=51.507, lon=-0.127),
    ]
    monkeypatch.setattr("agent.pipeline.search_gmaps_sublocation", lambda **kw: kw["on_page_leads"](raw_leads))
    monkeypatch.setattr("agent.website_verifier.verify_missing_websites_concurrently", lambda *a, **kw: None)
    monkeypatch.setattr(
        "agent.web_enricher.fetch_html_with_headers",
        lambda url, timeout=3.5: ('<html><body><a href="https://deliveroo.co.uk/menu/r1">Deliveroo</a></body></html>', {}),
    )

    plan = ActionPlan(
        user_prompt="Restaurants in London with online food delivery",
        keywords=["Restaurant"],
        country_code="gb",
        target_leads=2,
        sub_locations=[SubLocation(area_name="Central London, UK", lat=51.5074, lon=-0.1278, radius=3500.0)],
        filters=FilterConfig(website_requirement="has_real_website"),
        enrichment=EnrichmentConfig(enabled=True, extract_emails=False, extract_socials=False, detect_cms=True),
        website_intelligence=WebsiteIntelligencePlan(enabled=True, signals_required={"has_online_order": True}),
    )
    res = run_pipeline(plan, job_id="job_dir_1", session_owner="uid_dir", is_authenticated=True, export_files=False)
    assert {l.place_id for l in res["leads"]} == {"ok1"}


def test_c3_transient_429_fallback_does_not_poison_30_day_cache(tmp_path, monkeypatch):
    db_file = tmp_path / "cache_429.db"
    monkeypatch.setattr(temp_store, "TEMP_DB_PATH", db_file)
    temp_store.init_db_sync()

    def always_429(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "rate limit"})

    router = FreeLLMRouter(
        providers=[{"name": "gemini", "api_key": "secret_key_xyz", "model": "gemini-2.5-flash"}],
        transport=httpx.MockTransport(always_429),
    )
    plan = WebsiteIntelligencePlan(enabled=True, is_complex_logic=True, raw_condition="complex rule")
    q_hash = compute_query_hash(plan)
    resolved = []
    q = Layer3BatchQueue(router=router, on_resolved=lambda l, r: resolved.append(r), batch_size=1, idle_flush_sec=0.2)
    lead = LeadItem(place_id="p1", name="Shop", website_status="Has Own Website", website_url="https://transient429.com")
    q.enqueue(Layer3PendingJobItem(lead, "transient429.com", q_hash, "Custom", {}, [], "some text", plan))
    q.drain(timeout=5.0)
    q.close()

    assert len(resolved) == 1
    assert resolved[0].status == "uncertain"
    assert get_cached_verdict("transient429.com", q_hash, ttl_days=30) is None


def test_c4_missing_website_verifier_runs_when_website_intel_enabled(tmp_path, monkeypatch):
    db_file = tmp_path / "ver_intel.db"
    monkeypatch.setattr(temp_store, "TEMP_DB_PATH", db_file)
    temp_store.init_db_sync()

    raw_leads = [
        LeadItem(place_id="hidden1", name="Hidden Site Resto", category="Restaurant", phone="+442070000301", website_status="No Website", lat=51.507, lon=-0.127),
    ]
    verifier_called = {"count": 0}

    def fake_verifier(leads, **kw):
        verifier_called["count"] += 1
        for l in leads:
            if l.place_id == "hidden1":
                l.website_status = "Has Own Website"
                l.website_url = "https://recovered-resto.co.uk"

    monkeypatch.setattr("agent.pipeline.search_gmaps_sublocation", lambda **kw: kw["on_page_leads"](raw_leads))
    monkeypatch.setattr("agent.website_verifier.verify_missing_websites_concurrently", fake_verifier)
    monkeypatch.setattr(
        "agent.web_enricher.fetch_html_with_headers",
        lambda url, timeout=3.5: ('<html><body><a href="https://deliveroo.co.uk/menu/rec">Deliveroo</a></body></html>', {}),
    )

    plan = ActionPlan(
        user_prompt="Restaurants in London with online food delivery",
        keywords=["Restaurant"],
        country_code="gb",
        target_leads=1,
        sub_locations=[SubLocation(area_name="Central London, UK", lat=51.5074, lon=-0.1278, radius=3500.0)],
        filters=FilterConfig(website_requirement="has_real_website"),
        enrichment=EnrichmentConfig(enabled=True, extract_emails=False, extract_socials=False, detect_cms=True),
        website_intelligence=WebsiteIntelligencePlan(enabled=True, signals_required={"has_online_order": True}),
    )
    res = run_pipeline(plan, job_id="job_ver_1", session_owner="uid_ver", is_authenticated=True, export_files=False)
    assert verifier_called["count"] >= 1
    assert [l.place_id for l in res["leads"]] == ["hidden1"]


def test_c5_gemini_key_sent_in_header_not_url():
    seen_urls = []
    seen_headers = []

    def capture_transport(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        seen_headers.append(dict(request.headers))
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "[]"}]}}]})

    router = FreeLLMRouter(
        providers=[{"name": "gemini", "api_key": "TOP_SECRET_GEMINI_KEY", "model": "gemini-2.5-flash"}],
        transport=httpx.MockTransport(capture_transport),
    )
    plan = WebsiteIntelligencePlan(enabled=True, raw_condition="test")
    router.classify_batch_sync([BatchSiteInput("1", "a.com", "Custom", {}, "hi")], plan)
    assert seen_urls and "TOP_SECRET_GEMINI_KEY" not in seen_urls[0]
    assert seen_headers[0].get("x-goog-api-key") == "TOP_SECRET_GEMINI_KEY"


def test_i2_condition_before_location_keeps_clean_keyword_and_valid_location():
    ok, err_code, _ = validate_search_prompt("Restaurants with online food delivery in Smallville")
    assert ok is True
    assert err_code is None

    p1 = create_offline_fallback_plan("Plumbing supply stores selling brass fittings in Dallas, TX", skip_geocode=True)
    assert "brass fittings" not in p1.keywords[0].lower()
    assert "selling" not in p1.keywords[0].lower()
    assert p1.website_intelligence.enabled is True
    assert any("brass fittings" in lbl.lower() for lbl in p1.website_intelligence.niche_labels)


def test_i3_empty_spa_text_becomes_uncertain_not_no_match(tmp_path, monkeypatch):
    db_file = tmp_path / "spa.db"
    monkeypatch.setattr(temp_store, "TEMP_DB_PATH", db_file)
    temp_store.init_db_sync()

    engine = WebsiteIntelEngine()
    plan = WebsiteIntelligencePlan(enabled=True, niche_labels=["brass fittings"], raw_condition="brass fittings")
    lead = LeadItem(place_id="spa1", name="SPA Shop", website_status="Has Own Website", website_url="https://spa-empty.com")
    outcome = engine.evaluate_lead(lead, "<html><body><div id='root'></div></body></html>", {}, plan)
    assert outcome == "bonus"
    assert lead.website_intel["status"] == "uncertain"


def test_i4_nan_confidence_and_truncated_json_recovery():
    assert _parse_confidence("NaN") == 0.50
    assert _parse_confidence("inf") == 0.50
    assert _parse_confidence("-inf") == 0.50

    truncated = '[{"id":"1","match":true,"website_type":"Shop","confidence":0.9,"evidence":"ok"},{"id":"2","match":true,"website_type":"Cut'
    recovered = _extract_json_array(truncated)
    assert len(recovered) == 1
    assert recovered[0]["id"] == "1"


def test_i5_has_ga4_does_not_false_positive_on_g_recaptcha():
    html = '<html><body><div class="g-recaptcha g-container g-wrapper">Hello</div></body></html>'
    sigs, _ = extract_universal_signals(html, "https://example.com")
    assert sigs["has_ga4"] is False
