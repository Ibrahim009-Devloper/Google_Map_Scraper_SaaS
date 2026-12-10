from backend.seo_audit.crawler import crawl_site_for_audit
from backend.seo_audit.open_seo_checks import run_open_seo_checks, build_prioritized_work_queue


def test_crawler_detects_broken_links_redirects_and_blocks_ssrf():
    pages = {
        "https://demo-restaurant.co.uk/": {
            "url": "https://demo-restaurant.co.uk/",
            "final_url": "https://demo-restaurant.co.uk/",
            "status_code": 200,
            "redirect_hops": 0,
            "redirect_chain": [],
            "headers": {"content-type": "text/html"},
            "html": """
            <html><head><title>Demo Bistro</title><meta name="description" content="Best London bistro"></head>
            <body>
              <h1>Demo Bistro</h1>
              <a href="/menu">Menu</a>
              <a href="/old-offers">Old Offers</a>
              <a href="/missing-page">Broken Link</a>
              <a href="http://127.0.0.1/secret">SSRF</a>
              <a href="/brochure.pdf">PDF</a>
              <img src="http://demo-restaurant.co.uk/banner.jpg">
              <p>Fresh seasonal British cooking served daily in Soho London with warm hospitality.</p>
            </body></html>
            """,
        },
        "https://demo-restaurant.co.uk/menu": {
            "url": "https://demo-restaurant.co.uk/menu",
            "final_url": "https://demo-restaurant.co.uk/menu",
            "status_code": 200,
            "redirect_hops": 0,
            "redirect_chain": [],
            "headers": {"content-type": "text/html"},
            "html": """
            <html><head><title>Demo Bistro</title><meta name="description" content="Best London bistro"></head>
            <body><h1>Menu</h1><p>Short menu text.</p></body></html>
            """,
        },
        "https://demo-restaurant.co.uk/old-offers": {
            "url": "https://demo-restaurant.co.uk/old-offers",
            "final_url": "https://demo-restaurant.co.uk/specials",
            "status_code": 200,
            "redirect_hops": 2,
            "redirect_chain": [
                "https://demo-restaurant.co.uk/old-offers",
                "https://demo-restaurant.co.uk/offers",
                "https://demo-restaurant.co.uk/specials",
            ],
            "headers": {"content-type": "text/html"},
            "html": "<html><head><title>Specials</title></head><body><h1>Specials</h1><p>Daily lunch deals.</p></body></html>",
        },
        "https://demo-restaurant.co.uk/missing-page": {
            "url": "https://demo-restaurant.co.uk/missing-page",
            "final_url": "https://demo-restaurant.co.uk/missing-page",
            "status_code": 404,
            "redirect_hops": 0,
            "redirect_chain": [],
            "headers": {"content-type": "text/html"},
            "html": "Not Found",
        },
    }

    def fake_fetcher(url: str, timeout: float = 3.0):
        norm = url.rstrip("/")
        for k, v in pages.items():
            if k.rstrip("/") == norm:
                return v
        return {"url": url, "final_url": url, "status_code": 404, "redirect_hops": 0, "redirect_chain": [], "headers": {}, "html": ""}

    crawl = crawl_site_for_audit(
        "https://demo-restaurant.co.uk/",
        cached_home_html=pages["https://demo-restaurant.co.uk/"]["html"],
        cached_home_headers=pages["https://demo-restaurant.co.uk/"]["headers"],
        max_pages=6,
        total_budget_sec=5.0,
        page_fetcher=fake_fetcher,
    )
    assert len(crawl.pages) >= 3
    assert not any("127.0.0.1" in p.url or ".pdf" in p.url for p in crawl.pages)
    assert any("missing-page" in bl["url"] for bl in crawl.broken_links)

    issues, stats = run_open_seo_checks(crawl, homepage_signals={"has_contact_form": False, "has_ga4": False})
    assert stats["broken_links_count"] >= 1
    assert stats["redirect_chains_count"] >= 1
    assert stats["duplicate_titles_count"] >= 1
    assert stats["duplicate_metas_count"] >= 1
    assert stats["mixed_content_count"] >= 1
    assert issues["security_headers"].audit_status in ("Warning", "Fail")
    assert issues["html_lang_charset"].audit_status in ("Warning", "Fail")

    queue = build_prioritized_work_queue(issues, crawl)
    assert len(queue) > 0
    # Strictly ordered Critical -> Warning -> Info and NO Pass items
    sev_order = {"Critical": 0, "Warning": 1, "Info": 2}
    ranks = [sev_order[item["severity"]] for item in queue]
    assert ranks == sorted(ranks)
    assert all(item["status"] != "Pass" for item in queue)


def test_spa_js_rendered_guard_suppresses_false_positives():
    spa_html = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>App</title></head>'
        '<body><div id="root"></div><script src="/assets/index.js"></script><script src="/assets/vendor.js"></script></body></html>'
    )
    crawl = crawl_site_for_audit(
        "https://spa-app.example.com/",
        cached_home_html=spa_html,
        cached_home_headers={"strict-transport-security": "max-age=31536000"},
        max_pages=1,
        page_fetcher=lambda u, t=3.0: {"url": u, "final_url": u, "status_code": 200, "redirect_hops": 0, "redirect_chain": [], "headers": {}, "html": ""},
    )
    assert crawl.pages[0].is_js_rendered is True
    issues, _ = run_open_seo_checks(crawl, homepage_signals={"has_contact_form": False})
    assert "js_rendered_spa" in issues
    assert "JS-Rendered / Partial Audit" in issues["js_rendered_spa"].evidence
    # Must NOT raise false-positive Thin Content or Missing Contact Form failures on JS SPA
    assert issues["thin_content_pages"].audit_status == "Unverified"
    assert "website_missing_contact_form" not in issues
