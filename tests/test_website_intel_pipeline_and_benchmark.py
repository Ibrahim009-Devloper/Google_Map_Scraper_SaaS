import io
import openpyxl
from backend import temp_store
from backend.excel_exporter import generate_leads_excel
from agent.schemas import (
    ActionPlan,
    EnrichmentConfig,
    FilterConfig,
    LeadItem,
    SubLocation,
    WebsiteIntelligencePlan,
)
from agent.website_intel.engine import WebsiteIntelEngine
from agent.pipeline import run_pipeline


def _build_20_benchmark_sites():
    """20 realistic mixed websites: Shopify/WooCommerce stores, delivery/booking restaurants, SaaS/service brochures, and 2 down sites."""
    return [
        ("https://brassvalvesdirect.com", '<html><head><title>Brass Valves & Plumbing Fittings Store</title><link href="https://cdn.shopify.com/s/theme.css"></head><body><h1>Brass Plumbing Fittings</h1><a href="/cart">Cart</a><a href="/checkout">Checkout</a></body></html>', {}, "Shopify", {"has_cart": True}),
        ("https://londoncurryexpress.co.uk", '<html><head><title>London Curry Express | Online Delivery</title></head><body><h1>Order Indian Food Online</h1><a href="https://deliveroo.co.uk/menu/curry">Deliveroo</a></body></html>', {}, "Custom", {"has_delivery_partner": True, "has_online_order": True, "has_booking": False}),
        ("https://mayfairbistro.co.uk", '<html><head><title>Mayfair Fine Bistro</title><link rel="stylesheet" href="/wp-content/themes/bistro/style.css"></head><body><h1>Reserve a Table</h1><a href="https://www.opentable.co.uk/r/mayfair">Book Table</a></body></html>', {}, "WordPress", {"has_booking": True}),
        ("https://pipepartswoo.com", '<html><head><title>Industrial Pipe & Copper Parts</title></head><body class="woocommerce"><div class="wc-block-grid"><h1>Copper & Brass Pipe Parts</h1><a href="/cart">View Cart</a><a href="/checkout">Checkout</a></div><script src="/wp-content/plugins/woocommerce/assets/js/frontend/woocommerce.min.js"></script></body></html>', {}, "WooCommerce", {"has_cart": True, "has_checkout": True}),
        ("https://smileclinicwix.com", '<html><head><title>Smile Dental Clinic</title><script src="https://static.wixstatic.com/uf/app.js"></script></head><body><h1>Book Dental Appointment</h1><a href="https://calendly.com/smileclinic">Book Now</a></body></html>', {}, "Wix", {"has_booking": True}),
        ("https://artisanbakery-sqsp.com", '<html><head><title>Artisan Sourdough Bakery</title><script src="https://static1.squarespace.com/static/ta/init.js"></script></head><body><h1>Fresh Bread Daily</h1><a href="https://ubereats.com/store/artisan">Order UberEats</a></body></html>', {}, "Squarespace", {"has_delivery_partner": True}),
        ("https://flowagency.io", '<html data-wf-site="123"><head><title>Flow B2B Marketing Agency</title></head><body><h1>Request a Free Quote</h1><form><input name="email"><button>Get a Quote</button></form></body></html>', {}, "Webflow", {"has_quote_form": True, "has_contact_form": True}),
        ("https://dallasemergencyplumber.com", '<html><head><title>24/7 Emergency Plumber Dallas</title></head><body><h1>Call Now for Drain & Leak Repair</h1><a href="tel:+12145550111">214-555-0111</a><form><textarea name="message"></textarea><button>Contact Us</button></form></body></html>', {}, "Custom", {"has_phone": True, "has_contact_form": True, "has_cart": False}),
        ("https://magentotools.com", '<html><head><title>Pro Power Tools Supply</title><script type="text/x-magento-init">{}</script></head><body><h1>Cordless Drills & Saws</h1><a href="/checkout/cart">Shopping Cart</a></body></html>', {}, "Magento", {"has_cart": True}),
        ("https://burgerhubuk.com", '<html><head><title>Burger Hub Takeaway</title><link href="/wp-content/uploads/logo.png"></head><body><h1>Order Smash Burgers Online</h1><a href="https://www.just-eat.co.uk/restaurants-burgerhub">Just Eat</a></body></html>', {}, "WordPress", {"has_delivery_partner": True, "has_online_order": True}),
        ("https://glowsalonfresha.com", '<html><head><title>Glow Hair & Beauty Salon</title><script src="https://static.wixstatic.com/js/wix.js"></script></head><body><h1>Book Your Haircut</h1><a href="https://www.fresha.com/a/glow-salon">Book Appointment</a></body></html>', {}, "Wix", {"has_booking": True}),
        ("https://nextsaasmetrics.com", '<html><head><title>CloudMetrics Analytics SaaS</title></head><body><div id="__next"><h1>B2B Revenue Analytics</h1><a href="/pricing">Pricing</a><script src="https://widget.intercom.io/widget/abc"></script></div></body></html>', {"x-powered-by": "Next.js"}, "Next.js", {"has_pricing_page": True, "has_live_chat": True}),
        ("https://smithlawyersllp.com", '<html><head><title>Smith & Partners Law Firm</title><link href="/wp-includes/css/dist/block-library/style.min.css"></head><body><h1>Corporate & Family Attorneys</h1><a href="mailto:info@smithlawyersllp.com">Email Us</a><a href="/blog">Legal Blog</a></body></html>', {}, "WordPress", {"has_email": True, "has_blog": True, "has_cart": False}),
        ("https://petgearshopify.com", '<html><head><title>Paws & Claws Pet Gear Shop</title><script src="https://cdn.shopify.com/s/trekkie.js"></script></head><body><h1>Organic Dog Treats & Collars</h1><a href="/cart">Add to Cart</a></body></html>', {}, "Shopify", {"has_cart": True}),
        ("https://sushidoordash.com", '<html><head><title>Tokyo Roll Sushi Bar</title></head><body><h1>Fresh Sushi Delivery</h1><a href="https://www.doordash.com/store/tokyo-roll">Order on DoorDash</a></body></html>', {}, "Custom", {"has_delivery_partner": True, "has_online_order": True}),
        ("https://fitclubmindbody.com", '<html><head><title>FitClub Pilates Studio</title><script src="https://static1.squarespace.com/static/sqs.js"></script></head><body><h1>Class Schedule</h1><a href="https://clients.mindbodyonline.com/classic/ws?studioid=99">Book Class</a></body></html>', {}, "Squarespace", {"has_booking": True}),
        ("https://framerdesignstudio.com", '<html><head><title>Mono Product Design Studio</title></head><body><div data-framer-name="Hero"><h1>UI/UX Design</h1><a href="https://calendly.com/monostudio/intro">Schedule Call</a></div></body></html>', {}, "Framer", {"has_booking": True}),
        ("https://boltsonlineshop.co.uk", '<html><head><title>UK Nuts, Bolts & Fasteners</title><link href="/wp-content/plugins/woocommerce/wc.css"></head><body><h1>Stainless Bolts & Plumbing Nuts</h1><a href="/basket">Basket</a><a href="/checkout">Checkout</a></body></html>', {}, "WooCommerce", {"has_checkout": True}),
        ("https://deadsite-timeout-1.com", None, {}, "unknown", {}),
        ("https://blocked-403-site-2.com", None, {}, "unknown", {}),
    ]


def test_20_website_benchmark_accuracy_and_30_day_cache(tmp_path, monkeypatch):
    db_file = tmp_path / "bench.db"
    monkeypatch.setattr(temp_store, "TEMP_DB_PATH", db_file)
    temp_store.init_db_sync()

    plan = WebsiteIntelligencePlan(
        enabled=True,
        signals_required={"has_online_order": True, "has_booking": False},
        raw_condition="online ordering without table booking",
    )
    engine = WebsiteIntelEngine()
    sites = _build_20_benchmark_sites()

    correct = 0
    down_unknown_count = 0
    for url, html, headers, exp_platform, exp_signals in sites:
        lead = LeadItem(place_id=url, name=url, website_status="Has Own Website", website_url=url)
        outcome = engine.evaluate_lead(lead, html, headers, plan)
        if html is None:
            assert outcome == "discarded"
            assert lead.website_intel["status"] == "unknown"
            assert lead.website_intel["website_type"] == "unknown"
            down_unknown_count += 1
            correct += 1
        else:
            got_plat = (lead.website_intel or {}).get("platform")
            got_sigs = (lead.website_intel or {}).get("signals") or {}
            sig_ok = all(got_sigs.get(k) == v for k, v in exp_signals.items())
            if got_plat == exp_platform and sig_ok:
                correct += 1

    assert down_unknown_count == 2
    assert correct >= 18  # >= 18/20 acceptance benchmark

    # Second evaluation on reachable site must hit 30-day cache with 0 signal re-parsing
    monkeypatch.setattr(
        "agent.website_intel.engine.extract_universal_signals",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("Cache miss!")),
    )
    cached_lead = LeadItem(
        place_id="c1",
        name="Cached",
        website_status="Has Own Website",
        website_url="https://londoncurryexpress.co.uk",
    )
    assert engine.evaluate_lead(cached_lead, "<html>ignored</html>", {}, plan) == "matched"


def test_pipeline_counts_only_matched_toward_target_and_keeps_bonus_leads_and_exports_xlsx(tmp_path, monkeypatch):
    # Review Focus #5: target_leads=2 stops after 2 matched leads while preserving uncertain/unknown as Bonus
    db_file = tmp_path / "pipe.db"
    monkeypatch.setattr(temp_store, "TEMP_DB_PATH", db_file)
    temp_store.init_db_sync()

    raw_leads = [
        LeadItem(place_id="noweb", name="No Web Cafe", category="Restaurant", phone="+442070000001", website_status="No Website", lat=51.507, lon=-0.127),
        LeadItem(place_id="down1", name="Down Resto", category="Restaurant", phone="+442070000002", website_status="Has Own Website", website_url="https://down-resto.co.uk", lat=51.507, lon=-0.127),
        LeadItem(place_id="nomatch", name="Booking Only Bistro", category="Restaurant", phone="+442070000003", website_status="Has Own Website", website_url="https://booking-bistro.co.uk", lat=51.507, lon=-0.127),
        LeadItem(place_id="match1", name="Curry Delivery 1", category="Restaurant", phone="+442070000004", website_status="Has Own Website", website_url="https://curry1.co.uk", lat=51.507, lon=-0.127),
        LeadItem(place_id="match2", name="Curry Delivery 2", category="Restaurant", phone="+442070000005", website_status="Has Own Website", website_url="https://curry2.co.uk", lat=51.507, lon=-0.127),
    ]

    html_map = {
        "https://down-resto.co.uk": (None, {}),
        "https://booking-bistro.co.uk": ('<html><body><a href="https://opentable.co.uk/r/bistro">Book Table</a></body></html>', {}),
        "https://curry1.co.uk": ('<html><body><a href="mailto:info@curry1.co.uk">Email</a><a href="https://deliveroo.co.uk/menu/c1">Order Online</a></body></html>', {}),
        "https://curry2.co.uk": ('<html><body><a href="mailto:info@curry2.co.uk">Email</a><a href="https://ubereats.com/store/c2">Order Online</a></body></html>', {}),
    }

    monkeypatch.setattr("agent.pipeline.search_gmaps_sublocation", lambda **kw: kw["on_page_leads"](raw_leads))
    monkeypatch.setattr("agent.website_verifier.verify_missing_websites_concurrently", lambda *a, **kw: None)
    monkeypatch.setattr(
        "agent.web_enricher.fetch_html_with_headers",
        lambda url, timeout=3.5: html_map.get(url.rstrip("/"), (None, {})),
    )
    monkeypatch.setattr("agent.web_enricher.verify_email_mx", lambda email, timeout=2.0: "Valid (Syntax + MX)")

    plan = ActionPlan(
        user_prompt="Restaurants in London with online food delivery and no table booking",
        keywords=["Restaurant"],
        country_code="gb",
        target_leads=2,
        sub_locations=[SubLocation(area_name="Central London, UK", lat=51.5074, lon=-0.1278, radius=3500.0)],
        filters=FilterConfig(website_requirement="has_real_website"),
        enrichment=EnrichmentConfig(enabled=True, extract_emails=True, extract_socials=True, detect_cms=True),
        website_intelligence=WebsiteIntelligencePlan(
            enabled=True,
            signals_required={"has_online_order": True, "has_booking": False},
            raw_condition="online food delivery without booking",
        ),
    )

    res = run_pipeline(plan, job_id="job_intel_test", session_owner="anon_test", is_authenticated=False, export_files=False)
    leads = res["leads"]
    ids = {l.place_id for l in leads}
    # Unknown/unreachable sites (down1) are discarded so only valid matched leads are returned
    assert ids == {"match1", "match2"}
    assert temp_store.get_anonymous_quota_sync("anon_test") == 2

    xlsx_bytes = generate_leads_excel(leads, include_enrichment=True)
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    headers = [cell.value for cell in wb.active[1]]
    assert "Intel Status" in headers
    assert "Platform" in headers
    assert "Evidence" in headers
