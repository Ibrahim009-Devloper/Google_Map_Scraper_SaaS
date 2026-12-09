import datetime
from agent.schemas import ActionPlan, LeadItem, SubLocation, WebsiteIntelligencePlan
from agent.website_intel.schemas import SUPPORTED_SIGNALS, WebsiteIntelResult
from agent.website_intel.domain_cache import (
    normalize_cache_domain,
    get_cached_domain_layer1,
    set_cached_domain_layer1,
    compute_query_hash,
    get_cached_verdict,
    set_cached_verdict,
)
from backend import temp_store


def test_action_plan_and_lead_item_have_website_intel_fields():
    plan = ActionPlan(
        user_prompt="Plumbers in Dallas",
        keywords=["Plumber"],
        sub_locations=[SubLocation(area_name="Dallas", lat=32.77, lon=-96.79)],
    )
    assert plan.website_intelligence.enabled is False
    assert "has_online_order" in SUPPORTED_SIGNALS
    assert "has_booking" in SUPPORTED_SIGNALS

    lead = LeadItem(place_id="p1", name="Acme", website_status="Has Own Website")
    assert lead.website_intel is None


def test_domain_cache_hit_and_30_day_expiry(tmp_path, monkeypatch):
    db_file = tmp_path / "test_cache.db"
    monkeypatch.setattr(temp_store, "TEMP_DB_PATH", db_file)
    temp_store.init_db_sync()

    dom = normalize_cache_domain("https://www.ExampleShop.co.uk/products?a=1")
    assert dom == "exampleshop.co.uk"

    set_cached_domain_layer1(
        dom,
        platform="Shopify",
        signals={"has_cart": True, "has_booking": False},
        evidence=["cart link: /cart"],
        clean_text="Brass plumbing fittings and valves online shop",
    )
    hit = get_cached_domain_layer1(dom, ttl_days=30)
    assert hit is not None
    assert hit["platform"] == "Shopify"
    assert hit["signals"]["has_cart"] is True

    old_ts = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=31)).isoformat()
    set_cached_domain_layer1(dom, "Shopify", {"has_cart": True}, [], "old", checked_at=old_ts)
    assert get_cached_domain_layer1(dom, ttl_days=30) is None


def test_query_verdict_cache_roundtrip(tmp_path, monkeypatch):
    db_file = tmp_path / "test_verdict.db"
    monkeypatch.setattr(temp_store, "TEMP_DB_PATH", db_file)
    temp_store.init_db_sync()

    intel_plan = WebsiteIntelligencePlan(
        enabled=True,
        signals_required={"has_cart": True},
        niche_labels=["brass plumbing fittings"],
    )
    q_hash = compute_query_hash(intel_plan)
    res = WebsiteIntelResult(
        status="matched",
        website_type="brass plumbing fittings",
        website_type_confidence=0.88,
        platform="Shopify",
        signals={"has_cart": True},
        evidence=["H1: Brass Fittings"],
        website_intel_checked_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        is_bonus=False,
    )
    set_cached_verdict("acmesupply.com", q_hash, res)
    cached = get_cached_verdict("acmesupply.com", q_hash, ttl_days=30)
    assert cached is not None
    assert cached.status == "matched"
    assert cached.website_type_confidence == 0.88
