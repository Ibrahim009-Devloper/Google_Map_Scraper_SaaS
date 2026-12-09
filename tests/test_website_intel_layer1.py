from agent.website_intel.platform_detector import detect_platform
from agent.website_intel.signals import extract_universal_signals, evaluate_required_signals
from agent.website_intel.text_extractor import extract_hybrid_clean_text
from agent.website_intel.schemas import SUPPORTED_SIGNALS


SAMPLE_RESTAURANT_HTML = """
<!doctype html>
<html>
<head>
  <title>Spice Garden London | Authentic Indian Takeaway</title>
  <meta name="description" content="Order online for fast home delivery across East London.">
  <script async src="https://www.googletagmanager.com/gtag/js?id=G-ABC12345"></script>
  <script type="application/ld+json">{"@context":"https://schema.org","@type":"Restaurant","telephone":"+44 20 7946 0921"}</script>
</head>
<body>
  <nav><a href="/menu">Our Menu</a><a href="https://www.deliveroo.co.uk/menu/london/spice-garden">Order on Deliveroo</a></nav>
  <h1>Fresh Indian Food Delivered Hot</h1>
  <p>We prepare traditional curries, biryanis, and tandoori specials daily using fresh spices and local ingredients.</p>
  <a href="mailto:hello@spicegarden.co.uk">hello@spicegarden.co.uk</a>
  <a href="https://facebook.com/spicegardenuk">Facebook</a>
  <footer>Copyright © 2026 Spice Garden Ltd. <a href="/privacy-policy">Privacy Policy</a></footer>
</body>
</html>
"""


def test_extract_universal_signals_and_fast_gate():
    signals, evidence = extract_universal_signals(SAMPLE_RESTAURANT_HTML, "https://spicegarden.co.uk")
    for key in SUPPORTED_SIGNALS:
        assert key in signals
    assert signals["has_delivery_partner"] is True
    assert signals["has_online_order"] is True
    assert signals["has_booking"] is False
    assert signals["has_ga4"] is True
    assert signals["has_schema_org"] is True
    assert "Restaurant" in signals["schema_types"]
    assert signals["has_ssl"] is True
    assert signals["has_privacy_policy"] is True
    assert signals["copyright_year"] == 2026
    assert signals["has_recent_copyright"] is True
    assert any("deliveroo" in ev.lower() for ev in evidence)

    assert evaluate_required_signals(signals, {"has_online_order": True, "has_booking": False}) is True
    assert evaluate_required_signals(signals, {"has_booking": True}) is False


def test_platform_detector_subprocess_and_fallback():
    shopify_html = '<html><head><link href="https://cdn.shopify.com/s/files/1/theme.css"></head></html>'
    assert detect_platform(shopify_html, headers={}, cli_path="/nonexistent/wappalyzer-cli") == "Shopify"
    assert detect_platform("<html><body>Plain bespoke HTML</body></html>", cli_path="/nonexistent/cli") == "Custom"


def test_hybrid_clean_text_respects_word_budget():
    body = " ".join(["Precision brass plumbing fittings valves couplers adapters." for _ in range(80)])
    html = (
        "<html><head><title>Dallas Brass Supply</title>"
        "<meta name='description' content='Wholesale plumbing parts'></head>"
        f"<body><h1>Brass Valves & Couplers</h1><main><p>{body}</p></main></body></html>"
    )
    clean = extract_hybrid_clean_text(html, max_words=180)
    words = clean.split()
    assert 15 <= len(words) <= 185
    assert "Dallas Brass Supply" in clean
    assert "Brass Valves" in clean
