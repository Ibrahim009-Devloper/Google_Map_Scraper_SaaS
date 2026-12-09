import threading
from agent.website_intel.gliclass_runner import (
    GLiClassRunner,
    discover_high_value_internal_links,
)


def test_lazy_singleton_loads_backend_only_once():
    load_calls = 0

    def fake_loader():
        nonlocal load_calls
        load_calls += 1

        def fake_pipeline(text, labels, threshold=0.0):
            return [[{"label": labels[0], "score": 0.84}, {"label": labels[-1], "score": 0.12}]]

        return fake_pipeline

    runner = GLiClassRunner(pipeline_loader=fake_loader)
    results = []
    threads = [
        threading.Thread(
            target=lambda: results.append(
                runner.score_labels("Brass valves and fittings", ["brass fittings", "bakery"])
            )
        )
        for _ in range(6)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert load_calls == 1
    assert all(lbl == "brass fittings" and score == 0.84 for lbl, score in results)


def test_gliclass_unavailable_falls_back_to_uncertain_band():
    def broken_loader():
        raise RuntimeError("weights offline")

    runner = GLiClassRunner(pipeline_loader=broken_loader)
    lbl, score = runner.score_labels("Some text", ["brass fittings"])
    assert lbl is None
    assert 0.30 <= score < 0.70


def test_discover_high_value_internal_links_blocks_ssrf_external_and_pdfs():
    # Review Focus #3: block private/loopback IPs, off-domain links, and binary .pdf files
    html = """
    <html><body>
      <a href="http://127.0.0.1/shop">Localhost SSRF</a>
      <a href="https://ubereats.com/store/menu">External Delivery</a>
      <a href="/menu.pdf">PDF Menu</a>
      <a href="/about-us">About</a>
      <a href="/products/brass-fittings">Our Products</a>
      <a href="/services">Plumbing Services</a>
      <a href="/shop">Online Shop</a>
    </body></html>
    """
    links = discover_high_value_internal_links(html, "https://dallasplumbingsupply.com", max_links=2)
    assert len(links) == 2
    assert all(u.startswith("https://dallasplumbingsupply.com/") for u in links)
    assert not any("127.0.0.1" in u or ".pdf" in u or "ubereats" in u for u in links)
