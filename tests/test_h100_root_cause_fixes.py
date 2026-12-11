import pytest
from agent.schemas import (
    ActionPlan,
    EnrichmentConfig,
    FilterConfig,
    LeadItem,
    SubLocation,
    WebsiteIntelligencePlan,
)
from agent.planner import (
    apply_deterministic_safeguards,
    extract_rating_range,
    _is_key_cooling_down,
    _mark_key_cooldown,
)
from agent.website_intel.engine import WebsiteIntelEngine
from agent.website_verifier import is_valid_business_domain


def _dummy_plan(prompt: str, **kwargs) -> ActionPlan:
    return ActionPlan(
        user_prompt=prompt,
        keywords=kwargs.get("keywords", ["Restaurant"]),
        country_code="gb",
        sub_locations=[SubLocation(area_name="London", lat=51.5, lon=-0.12, radius=3000)],
        target_leads=5,
        filters=kwargs.get("filters", FilterConfig()),
        enrichment=kwargs.get("enrichment", EnrichmentConfig()),
        website_intelligence=kwargs.get("website_intelligence", WebsiteIntelligencePlan()),
    )


def test_rating_below_4_is_strict_3_99():
    r_min, r_max = extract_rating_range("5 restaurants in Manchester with rating below 4")
    assert r_min == 0.0
    assert r_max == 3.99

    # Even if LLM sets 4.0, deterministic safeguard tightens it to 3.99
    plan = _dummy_plan(
        "5 restaurants in Manchester with rating below 4",
        filters=FilterConfig(max_rating=4.0),
    )
    out = apply_deterministic_safeguards(plan, plan.user_prompt)
    assert out.filters.max_rating == 3.99


def test_mixed_and_verified_email_enforced_and_has_email_stripped():
    prompt = "5 dentists in London with online booking and verified email"
    plan = _dummy_plan(
        prompt,
        keywords=["Dentists"],
        filters=FilterConfig(must_have_email=False),
        website_intelligence=WebsiteIntelligencePlan(
            enabled=True,
            signals_required={"has_booking": True, "has_email": True},
        ),
    )
    out = apply_deterministic_safeguards(plan, prompt)
    assert out.filters.must_have_email is True
    assert out.enrichment.enabled is True
    assert out.enrichment.extract_emails is True
    assert "has_email" not in out.website_intelligence.signals_required
    assert out.website_intelligence.signals_required.get("has_booking") is True


def test_weak_website_uses_seo_score_and_strips_impossible_false_ands():
    prompt = "5 cafes in Manchester with weak website"
    plan = _dummy_plan(
        prompt,
        keywords=["Cafes"],
        enrichment=EnrichmentConfig(enabled=True, audit_seo=False),
        website_intelligence=WebsiteIntelligencePlan(
            enabled=True,
            signals_required={
                "has_ssl": False,
                "has_contact_form": False,
                "has_live_chat": False,
                "has_social_links": False,
            },
            niche_labels=["weak website"],
        ),
    )
    out = apply_deterministic_safeguards(plan, prompt)
    assert out.enrichment.audit_seo is True
    assert out.filters.max_seo_score == 55
    assert out.filters.website_requirement == "has_real_website"
    assert out.website_intelligence.niche_labels == []
    assert out.website_intelligence.signals_required == {}
    assert out.website_intelligence.enabled is False


def test_overconstrained_ecommerce_and_delivery_signals_cleaned():
    # H099: surfboards online with cart+checkout+online_order
    p99 = "5 surf shops in Sydney that sell surfboards online"
    plan99 = _dummy_plan(
        p99,
        keywords=["Surf Shops"],
        website_intelligence=WebsiteIntelligencePlan(
            enabled=True,
            signals_required={"has_online_order": True, "has_cart": True, "has_checkout": True},
            niche_labels=["surfboards"],
        ),
    )
    out99 = apply_deterministic_safeguards(plan99, p99)
    assert out99.website_intelligence.signals_required == {}
    assert out99.website_intelligence.enabled is True

    # H094: halal restaurants with online food delivery (both online_order + delivery_partner)
    p94 = "5 halal restaurants in New York with online food delivery"
    plan94 = _dummy_plan(
        p94,
        keywords=["Halal Restaurants"],
        website_intelligence=WebsiteIntelligencePlan(
            enabled=True,
            signals_required={"has_online_order": True, "has_delivery_partner": True},
            niche_labels=["online food delivery"],
        ),
    )
    out94 = apply_deterministic_safeguards(plan94, p94)
    assert out94.website_intelligence.signals_required == {}

    # H061: unrequested contact_form + phone + email stripped & generic Agency upgraded
    p61 = "5 agencies in London that do UK visa processing and bring people from Bangladesh"
    plan61 = _dummy_plan(
        p61,
        keywords=["Agency"],
        website_intelligence=WebsiteIntelligencePlan(
            enabled=True,
            signals_required={"has_contact_form": True, "has_phone": True, "has_email": True},
            niche_labels=["UK visa processing", "Bangladesh"],
        ),
    )
    out61 = apply_deterministic_safeguards(plan61, p61)
    assert out61.website_intelligence.signals_required == {}
    assert out61.keywords == ["Visa Consultant"]


def test_generic_shop_keywords_upgraded():
    p51 = "5 shops in London that sell avocado fruit online"
    plan51 = _dummy_plan(p51, keywords=["Shops"])
    out51 = apply_deterministic_safeguards(plan51, p51)
    assert out51.keywords == ["Greengrocer"]

    p53 = "5 shops in Dhaka that sell handmade jamdani sarees online"
    plan53 = _dummy_plan(p53, keywords=["Shop"])
    out53 = apply_deterministic_safeguards(plan53, p53)
    assert out53.keywords == ["Saree Shop"]


def test_wi_engine_hard_rejects_negative_signal_even_when_complex_logic():
    engine = WebsiteIntelEngine()
    lead = LeadItem(
        place_id="test_kathmandu",
        name="The Great Kathmandu Restaurant",
        website_status="Has Own Website",
        website_url="http://www.greatkathmandu.com/",
    )
    intel_plan = WebsiteIntelligencePlan(
        enabled=True,
        signals_required={"has_online_order": True, "has_booking": False},
        niche_labels=["online food delivery"],
        is_complex_logic=True,
        raw_condition="online food delivery and no table booking",
    )
    html = """
    <html><head><title>Great Kathmandu</title></head>
    <body>
      <a href="/book">Book a table</a>
      <a href="https://deliveroo.co.uk/menu/kathmandu">Order delivery direct</a>
    </body></html>
    """
    outcome = engine.evaluate_lead(
        lead=lead,
        html=html,
        headers={},
        intel_plan=intel_plan,
    )
    assert outcome == "discarded"
    assert lead.website_intel["status"] == "no_match"


def test_website_verifier_blocks_observed_directory_domains():
    for bad_url in [
        "https://www.bizseek.co.uk/william-plumbing-heating-westminster-07403-925494",
        "https://bizzr.uk/plumber/london/NW1-9PJ/plumbing-pros-doctors-camden/",
        "https://sbruk.com/services/provider/westminster-flow-rite/",
        "https://tradehand.com/plumbers/uk/london/camden/top-notch-plumbing",
        "https://www.provenexpert.com/en-gb/leak-lock/",
        "https://www.locaji.co.uk/greater-manchester/salford/costa-coffee/5414/",
        "https://caribbean-nice-tasty.eatwithnia.com/",
    ]:
        assert is_valid_business_domain(bad_url) is False, f"Should block {bad_url}"

    assert is_valid_business_domain("https://www.sw1dentalstudio.co.uk/") is True


def test_planner_key_cooldown():
    test_key = "gsk_test_dummy_cooldown_key_123"
    assert _is_key_cooling_down(test_key) is False
    _mark_key_cooldown(test_key, "Error code: 429 - tokens per day (TPD)")
    assert _is_key_cooling_down(test_key) is True


def test_t12_visa_prompt_triggers_website_intelligence_and_directory_blocking():
    from agent.planner import compile_website_intelligence_plan
    from agent.web_enricher import is_directory_or_franchise_subpage

    wi = compile_website_intelligence_plan(
        "5 agencies in London that do UK visa processing and bring people from Bangladesh"
    )
    assert wi.enabled is True
    assert len(wi.niche_labels) >= 1

    assert is_directory_or_franchise_subpage("https://wanderlog.com/place/details/10057497/test") is True
    assert is_directory_or_franchise_subpage("https://usmapiz.org/details/bon-appetit-restaurant-ChIJrVs") is True
    assert is_directory_or_franchise_subpage("https://indiecoffee.london/cafes/montparnasse-cafe", business_name="Montparnasse Cafe") is True
    assert is_directory_or_franchise_subpage("https://unseen-cityguide.co.uk/venues/montparnasse-cafe", business_name="Montparnasse Cafe") is True
    assert is_directory_or_franchise_subpage("https://www.sw1dentalstudio.co.uk/", business_name="SW1 Dental Studio") is False
    assert is_directory_or_franchise_subpage("https://montparnassecafe.co.uk/cafe/montparnasse-cafe", business_name="Montparnasse Cafe") is False


def test_deep_probe_ats_and_catalog_and_full_page_snippets():
    import json
    from agent.website_intel.deep_probe import (
        detect_ats_api_urls,
        extract_targeted_snippets,
        probe_ats_jobs,
        probe_product_catalog,
    )

    # 1. Full-page snippet extraction beyond 180 words
    filler = " ".join(["culture benefits diversity team mission values"] * 40)
    long_html = f"<html><body><h1>Careers</h1><p>{filler}</p><h3>Senior Data Analyst (London)</h3></body></html>"
    snips = extract_targeted_snippets(long_html, ["data analyst hiring"])
    assert any("Senior Data Analyst" in s for s in snips)

    # 2. Greenhouse ATS JSON API probe
    ats_html = '<a href="https://boards.greenhouse.io/acmetech">View Open Roles</a>'
    ats_list = detect_ats_api_urls(ats_html, "https://acmetech.com/careers")
    assert ats_list and ats_list[0][0] == "greenhouse"

    def fake_ats_fetcher(u: str):
        if "boards-api.greenhouse.io/v1/boards/acmetech/jobs" in u:
            return json.dumps({
                "jobs": [
                    {"title": "Account Executive", "absolute_url": "https://boards.greenhouse.io/acmetech/jobs/1"},
                    {"title": "Senior Data Analyst", "absolute_url": "https://boards.greenhouse.io/acmetech/jobs/2"},
                ]
            })
        return None

    board_url, roles = probe_ats_jobs(ats_html, "https://acmetech.com/careers", ["data analyst"], fake_ats_fetcher)
    assert board_url == "https://boards.greenhouse.io/acmetech/jobs/2"
    assert any("Senior Data Analyst" in r for r in roles)

    # 3. Shopify deep product catalog probe
    def fake_shop_fetcher(u: str):
        if "/search/suggest.json" in u and "avocado" in u:
            return json.dumps({
                "resources": {
                    "results": {
                        "products": [
                            {"title": "Organic Hass Avocados (Pack of 2)", "url": "/products/organic-hass-avocados", "price": "3.50"}
                        ]
                    }
                }
            })
        return None

    prod_url, prod_hits = probe_product_catalog("https://freshgrocer.co.uk/", "Shopify", ["avocado fruit"], fake_shop_fetcher)
    assert prod_url == "https://freshgrocer.co.uk/products/organic-hass-avocados"
    assert any("Avocados" in h for h in prod_hits)


def test_llm_router_rejects_ungrounded_prompt_parroting():
    import json
    import httpx
    from agent.website_intel.llm_router import BatchSiteInput, FreeLLMRouter

    # Fake LLM that parrots "Bangladesh" even though site_1's text NEVER mentions Bangladesh
    fake_reply = json.dumps([
        {
            "id": "site_1",
            "match": True,
            "website_type": "UK visa agency",
            "confidence": 0.90,
            "quote": "UK visa processing for Bangladesh applicants",
            "evidence": "Agency does UK visa processing and brings people from Bangladesh.",
        },
        {
            "id": "site_2",
            "match": True,
            "website_type": "UK visa agency",
            "confidence": 0.92,
            "quote": "UK Spouse and Skilled Worker Visa from Bangladesh",
            "evidence": "https://realbdvisa.co.uk/bangladesh offers UK visa processing for Bangladeshi applicants.",
        },
    ])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": fake_reply}}]})

    router = FreeLLMRouter(
        providers=[{"name": "groq", "cooldown_key": "groq_test", "api_key": "test", "model": "test"}],
        transport=httpx.MockTransport(handler),
    )
    intel_plan = WebsiteIntelligencePlan(
        enabled=True,
        niche_labels=["UK visa processing", "Bangladesh"],
        raw_condition="UK visa processing and bring people from Bangladesh",
    )
    items = [
        BatchSiteInput(
            site_id="site_1",
            domain="genericvisa.co.uk",
            platform="WordPress",
            signals={},
            clean_text="We help clients worldwide with UK Skilled Worker visas and immigration advice in London.",
        ),
        BatchSiteInput(
            site_id="site_2",
            domain="realbdvisa.co.uk",
            platform="WordPress",
            signals={},
            clean_text="Page(https://realbdvisa.co.uk/bangladesh): UK Spouse and Skilled Worker Visa from Bangladesh.",
        ),
    ]
    verdicts = router.classify_batch_sync(items, intel_plan)
    assert verdicts["site_1"].status == "uncertain"
    assert verdicts["site_2"].status == "matched"
    assert "Bangladesh" in verdicts["site_2"].evidence


def test_nonsense_prompt_and_cbd_dental_email_and_cache_version():
    from agent.planner import validate_search_prompt
    from agent.web_enricher import score_email
    from agent.website_intel.domain_cache import CACHE_SCHEMA_VERSION

    assert CACHE_SCHEMA_VERSION >= 5

    ok, code, msg = validate_search_prompt("5 zqxjklm businesses in Nowhereville")
    assert ok is False
    assert code in ("INVALID_PROMPT", "INVALID_LOCATION")

    ok2, code2, _ = validate_search_prompt("5 dentists in Nowhereville")
    assert ok2 is False
    assert code2 == "INVALID_LOCATION"

    ok3, _, _ = validate_search_prompt("5 plumbers in Dallas, TX")
    assert ok3 is True

    # Branch-specific email beats generic parent-chain reception@
    s_branch = score_email("reception.sydneycbd@nationaldentalcare.com.au", "https://www.cbddental.com.au/")
    s_generic = score_email("reception@nationaldentalcare.com.au", "https://www.cbddental.com.au/")
    assert s_branch > s_generic
