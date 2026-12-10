import time
from fastapi.testclient import TestClient
from agent.planner import create_offline_fallback_plan


def test_plain_maps_prompt_disables_website_enrichment_and_intel():
    plan = create_offline_fallback_plan("50 Plumbers in Dallas, TX", skip_geocode=True)
    assert plan.enrichment.enabled is False
    assert plan.website_intelligence.enabled is False
    assert plan.keywords == ["Plumber"]


def test_no_website_prompt_sets_no_website_without_enrichment():
    plan = create_offline_fallback_plan("Plumbers in East London with no website", skip_geocode=True)
    assert plan.filters.website_requirement == "no_website"
    assert plan.enrichment.enabled is False
    assert plan.website_intelligence.enabled is False


def test_email_and_seo_prompts_enable_full_website_enrichment():
    p_email = create_offline_fallback_plan("Dentists in Miami, FL with verified email", skip_geocode=True)
    assert p_email.enrichment.enabled is True
    assert p_email.enrichment.extract_emails is True
    assert p_email.enrichment.extract_socials is True
    assert p_email.enrichment.detect_cms is True
    assert p_email.filters.must_have_email is True
    assert p_email.website_intelligence.enabled is False

    p_seo = create_offline_fallback_plan("Roofers in Dallas, TX with SEO audit and pagespeed", skip_geocode=True)
    assert p_seo.enrichment.enabled is True
    assert p_seo.enrichment.audit_seo is True
    # PageSpeed is strictly on-demand (Full SEO PDF / single audit) to avoid bulk 429 rate limits
    assert p_seo.enrichment.seo_run_pagespeed is False


def test_website_intel_prompt_compiles_signals_niche_and_strips_keyword_clause():
    # Review Focus #1: condition clauses must NOT leak into Google Maps keywords
    p1 = create_offline_fallback_plan(
        "Restaurants in London with online food delivery and no table booking",
        skip_geocode=True,
    )
    assert p1.keywords == ["Restaurant"]
    assert p1.enrichment.enabled is True
    assert p1.enrichment.extract_emails is True
    assert p1.website_intelligence.enabled is True
    assert p1.website_intelligence.signals_required.get("has_online_order") is True
    assert p1.website_intelligence.signals_required.get("has_booking") is False

    p2 = create_offline_fallback_plan(
        "Plumbing supply stores in Dallas, TX selling brass fittings",
        skip_geocode=True,
    )
    assert "selling brass fittings" not in p2.keywords[0].lower()
    assert p2.website_intelligence.enabled is True
    assert any("brass fittings" in lbl.lower() for lbl in p2.website_intelligence.niche_labels)


def test_scrape_start_preserves_planner_flags_when_ui_sends_no_toggles(monkeypatch):
    # Review Focus #2: toggle-free UI payload must not clobber planner enrichment/email/SEO/intel
    import backend.main as main_mod

    captured_plans = []

    def fake_run_pipeline(plan, **kwargs):
        captured_plans.append(plan)
        return {"status": "completed", "leads": [], "total_raw": 0, "total_filtered": 0}

    monkeypatch.setattr(
        main_mod,
        "generate_plan",
        lambda prompt, provider=None, target_leads=None: create_offline_fallback_plan(
            prompt, target_leads=target_leads, skip_geocode=True
        ),
    )
    monkeypatch.setattr(main_mod, "run_pipeline", fake_run_pipeline)

    client = TestClient(main_mod.app)
    resp = client.post(
        "/api/scrape/start",
        json={"prompt": "Dentists in Dallas, TX with verified email and SEO audit", "target_leads": 10},
        headers={"X-Device-Fingerprint": "fp_planner_preserve_test"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["enrichment_enabled"] is True
    for _ in range(25):
        if captured_plans:
            break
        time.sleep(0.02)
    assert len(captured_plans) == 1
    assert captured_plans[0].enrichment.enabled is True
    assert captured_plans[0].enrichment.audit_seo is True
    assert captured_plans[0].filters.must_have_email is True


def test_quirky_avocado_and_banglish_prompts_and_shop_subpage_match(tmp_path, monkeypatch):
    from backend import temp_store
    from agent.schemas import LeadItem
    from agent.website_intel.engine import WebsiteIntelEngine

    monkeypatch.setattr(temp_store, "TEMP_DB_PATH", tmp_path / "intel_quirky.db")
    temp_store.init_db_sync()

    # 1. Banglish + English quirky niche prompts
    p_en = create_offline_fallback_plan(
        "Grocery stores in Los Angeles, CA selling avocados on their website",
        skip_geocode=True,
    )
    assert p_en.website_intelligence.enabled is True
    assert any("avocado" in lbl.lower() for lbl in p_en.website_intelligence.niche_labels)

    p_bn = create_offline_fallback_plan(
        "Fruit shops in Dhaka যারা website e avocado bikri kore",
        skip_geocode=True,
    )
    assert p_bn.website_intelligence.enabled is True
    assert any("avocado" in lbl.lower() for lbl in p_bn.website_intelligence.niche_labels)

    # 2. Store with generic homepage but avocados on /shop subpage MUST match (not discard!)
    class LowHomepageRunner:
        def score_labels(self, text, labels):
            if "avocado" in text.lower():
                return (labels[0], 0.85)
            return (labels[0], 0.12)

    engine = WebsiteIntelEngine(gliclass_runner=LowHomepageRunner())
    lead = LeadItem(
        place_id="avo_1",
        name="LA Fresh Market",
        website_status="Has Own Website",
        website_url="https://lafreshmarket.example.com",
    )
    home_html = (
        "<html><head><title>LA Fresh Market</title></head>"
        "<body><h1>Organic Produce</h1><a href='/shop'>Shop Now</a>"
        "<p>Fresh fruits and vegetables delivered daily across Los Angeles.</p></body></html>"
    )
    shop_html = (
        "<html><body><h1>Shop Produce</h1>"
        "<p>Hass Avocados - $2.50 each, Organic Avocados box available.</p></body></html>"
    )
    outcome = engine.evaluate_lead(
        lead,
        home_html,
        {},
        p_en.website_intelligence,
        subpage_fetcher=lambda u: shop_html if "/shop" in u else "",
    )
    assert outcome == "matched"
    assert lead.website_intel["status"] == "matched"
    assert any("avocado" in str(e).lower() for e in lead.website_intel["evidence"])


def test_hiring_intent_enables_website_enrichment_and_plain_english_steps():
    from agent.planner import build_plain_english_plan_steps

    plan = create_offline_fallback_plan(
        "Looking for software company in London, UK. who are looking for software engineers",
        skip_geocode=True,
    )
    assert plan.enrichment.enabled is True
    assert plan.enrichment.extract_emails is True
    assert plan.enrichment.extract_socials is True
    assert plan.website_intelligence.enabled is True
    assert plan.website_intelligence.signals_required.get("has_careers") is True
    assert any("software engineer" in lbl.lower() for lbl in plan.website_intelligence.niche_labels)

    steps = build_plain_english_plan_steps(plan)
    assert 2 <= len(steps) <= 4
    joined = " ".join(steps).lower()
    assert "google maps" in joined
    assert "website" in joined
    # Must stay plain English — no internal technical jargon
    for jargon in ("gliclass", "curl_cffi", "selectolax", "json", "sse", "enrichment.enabled"):
        assert jargon not in joined


def test_universal_target_paths_reject_if_routes_to_verifier_and_blocks_junk_corp_emails(tmp_path, monkeypatch):
    from backend import temp_store
    from agent.schemas import LeadItem
    from agent.web_enricher import is_valid_email
    from agent.website_intel.engine import WebsiteIntelEngine
    from agent.website_intel.gliclass_runner import discover_high_value_internal_links

    monkeypatch.setattr(temp_store, "TEMP_DB_PATH", tmp_path / "univ_verifier.db")
    temp_store.init_db_sync()

    plan = create_offline_fallback_plan(
        "Looking for software company in London, UK. who are looking for software engineers",
        skip_geocode=True,
    )
    wi = plan.website_intelligence
    assert wi.target_paths and "greenhouse.io" in wi.target_paths
    assert wi.proof_criteria
    assert wi.reject_if

    # Dynamic target link discovery finds external ATS (greenhouse.io) + internal /careers
    home_html = (
        "<html><body><h1>Acme Software</h1>"
        "<a href='/careers'>Careers</a>"
        "<a href='https://boards.greenhouse.io/acmesoftware'>Open Roles</a>"
        "<p>We build cloud software and provide software engineers.</p></body></html>"
    )
    found_links = discover_high_value_internal_links(
        home_html, "https://acme.example.com", max_links=2, target_paths=wi.target_paths
    )
    assert any("boards.greenhouse.io/acmesoftware" in u for u in found_links)

    # With reject_if set, outsourcing agency must NOT auto-match via GLiClass; it routes to Layer-3 Verifier
    queued = []

    class DummyQueue:
        def enqueue(self, item):
            queued.append(item)

    class HighScoreRunner:
        def score_labels(self, text, labels):
            return (labels[0], 0.91)

    engine = WebsiteIntelEngine(gliclass_runner=HighScoreRunner(), batch_queue=DummyQueue())
    lead = LeadItem(
        place_id="agency_1",
        name="GoodCore Outsourcing",
        website_status="Has Own Website",
        website_url="https://goodcore.example.com",
    )
    outcome = engine.evaluate_lead(
        lead,
        home_html,
        {},
        wi,
        subpage_fetcher=lambda u: "<html><body><h2>No open positions right now</h2></body></html>",
    )
    assert outcome == "queued_layer3"
    assert len(queued) == 1
    assert "boards.greenhouse.io/acmesoftware" in queued[0].clean_text

    # Non-outreach corporate emails rejected
    assert is_valid_email("esg@blackberry.com") is False
    assert is_valid_email("pr@sprinklr.com") is False
    assert is_valid_email("privacy@acme.com") is False
    assert is_valid_email("careers@acme.com") is True
