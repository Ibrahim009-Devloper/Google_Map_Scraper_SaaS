"""Tests for v2 ported features across agent, proxy_manager, security, and FastAPI routes."""

from __future__ import annotations

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient

import proxy_manager
from agent.gmaps_parser import (
    extract_address_from_bdata,
    extract_neighborhood_from_bdata,
    parse_single_business,
)
from agent.schemas import FilterConfig, LeadItem, SocialLinks
from agent.pipeline import haversine_km
from agent.planner import (
    is_strict_filter_active,
    normalize_bengali_digits,
    strip_filter_phrases,
)
from agent.web_enricher import (
    discover_target_subpages,
    extract_address_from_jsonld,
    extract_phone_from_html,
    is_info_complete,
    is_machine_hash_token,
    is_safe_public_url,
)
from backend import security
from backend.main import app


# ---------------------------------------------------------------------------
# 1. gmaps_parser
# ---------------------------------------------------------------------------


def _make_bdata(size: int = 190) -> list:
    return [None] * size


def test_extract_address_from_bdata_stages():
    # Stage 1: b_data[39] primary formatted full address
    b1 = _make_bdata()
    b1[39] = "123 Main St, Dhaka 1212"
    assert extract_address_from_bdata(b1, "Test Biz") == "123 Main St, Dhaka 1212"

    # Stage 2: b_data[2] address lines array (with deduplication)
    b2 = _make_bdata()
    b2[2] = ["20 St Thomas St", "London SE1 9RS", "London SE1 9RS", "United Kingdom"]
    assert extract_address_from_bdata(b2, "Test Biz") == "20 St Thomas St, London SE1 9RS, United Kingdom"

    # Stage 3: b_data[183][1] structured address components
    b3 = _make_bdata()
    b3[183] = [None, ["Suite 4", "45 Park Ave", "Midtown", "New York", "10016", "NY", "USA"]]
    assert extract_address_from_bdata(b3, "Test Biz") == "Suite 4, 45 Park Ave, Midtown, New York, NY, 10016, USA"

    # Stage 4: b_data[18] fallback display label with business-name stripping
    b4 = _make_bdata()
    b4[18] = "Acme Dental, 77 Broadway, Austin, TX"
    assert extract_address_from_bdata(b4, "Acme Dental") == "77 Broadway, Austin, TX"

    # Empty returns None
    assert extract_address_from_bdata(_make_bdata(), "Acme Dental") is None


def test_extract_neighborhood_from_bdata():
    b1 = _make_bdata()
    b1[14] = "Gulshan"
    assert extract_neighborhood_from_bdata(b1) == "Gulshan"

    b2 = _make_bdata()
    b2[166] = "Shoreditch"
    assert extract_neighborhood_from_bdata(b2) == "Shoreditch"

    b3 = _make_bdata()
    b3[183] = [None, [None, None, "Banani", "Dhaka"]]
    assert extract_neighborhood_from_bdata(b3) == "Banani"

    b4 = _make_bdata()
    b4[183] = [None, [None, None, None, "Dhaka"]]
    assert extract_neighborhood_from_bdata(b4) == "Dhaka"

    assert extract_neighborhood_from_bdata(_make_bdata()) is None


def test_parse_single_business_service_area_fallback():
    b_data = _make_bdata()
    b_data[11] = "Quick Plumbers"
    b_data[78] = "ChIJServiceArea123"
    b_data[13] = ["Plumber", "Service establishment"]
    item = [None] * 15
    item[14] = b_data

    lead = parse_single_business(item)
    assert lead is not None
    assert lead.address == "Service Area Business (Hidden on Maps)"


# ---------------------------------------------------------------------------
# 2. pipeline
# ---------------------------------------------------------------------------


def test_haversine_km():
    assert haversine_km(23.8103, 90.4125, 23.8103, 90.4125) == 0.0
    # Dhaka to Chittagong is ~214 km
    dist_dhaka_ctg = haversine_km(23.8103, 90.4125, 22.3569, 91.7832)
    assert 200.0 < dist_dhaka_ctg < 230.0
    # Dhaka to London is > 7000 km (well above 250 km geo-sanity threshold)
    dist_dhaka_lon = haversine_km(23.8103, 90.4125, 51.5074, -0.1278)
    assert dist_dhaka_lon > 7000.0


# ---------------------------------------------------------------------------
# 3. planner
# ---------------------------------------------------------------------------


def test_normalize_bengali_digits():
    assert normalize_bengali_digits("৫০ টি লিড") == "50 টি লিড"
    assert normalize_bengali_digits("০১২৩৪৫৬৭৮৯") == "0123456789"
    assert normalize_bengali_digits("") == ""


def test_strip_filter_phrases():
    cleaned = strip_filter_phrases(
        "50 leads dentists in Dhaka with rating above 4.5 stars and 100+ reviews with website and email"
    )
    assert "dentists" in cleaned.lower()
    assert "dhaka" in cleaned.lower()
    assert "4.5" not in cleaned
    assert "100+" not in cleaned
    assert "50 leads" not in cleaned.lower()


def test_is_strict_filter_active():
    assert is_strict_filter_active(FilterConfig()) is False
    assert is_strict_filter_active(FilterConfig(max_rating=3.5)) is True
    assert is_strict_filter_active(FilterConfig(min_rating=4.5)) is True
    assert is_strict_filter_active(FilterConfig(must_have_email=True)) is True
    assert is_strict_filter_active(FilterConfig(website_requirement="no_website")) is True
    assert is_strict_filter_active(FilterConfig(max_reviews=20)) is True


# ---------------------------------------------------------------------------
# 4. web_enricher
# ---------------------------------------------------------------------------


def test_is_safe_public_url():
    assert is_safe_public_url("https://example.com/contact") is True
    assert is_safe_public_url("http://8.8.8.8") is True

    for unsafe in (
        "http://localhost:8000/admin",
        "http://127.0.0.1/internal",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/secret",
        "http://192.168.1.1",
        "http://[::1]:8080",
        "ftp://example.com/file",
        "file:///etc/passwd",
        "",
    ):
        assert is_safe_public_url(unsafe) is False, f"Expected unsafe: {unsafe}"


def test_is_machine_hash_token():
    assert is_machine_hash_token("a1b2c3d4e5f6a1b2") is True
    assert is_machine_hash_token("550e8400-e29b-41d4-a716-446655440000") is True
    assert is_machine_hash_token("1234567890") is True
    assert is_machine_hash_token("contact") is False
    assert is_machine_hash_token("john.doe") is False


def test_extract_phone_from_html():
    html_tel = '<html><body><a href="tel:+1-555-234-5678">Call Us</a></body></html>'
    soup_tel = BeautifulSoup(html_tel, "html.parser")
    phone_tel = extract_phone_from_html(soup_tel, country_code="us")
    assert phone_tel is not None and "555" in phone_tel

    html_itemprop = '<html><body><span itemprop="telephone">+44 20 7946 0958</span></body></html>'
    soup_item = BeautifulSoup(html_itemprop, "html.parser")
    phone_item = extract_phone_from_html(soup_item, country_code="gb")
    assert phone_item is not None and "460958" in phone_item

    soup_empty = BeautifulSoup("<html><body>Hello</body></html>", "html.parser")
    phone_jsonld = extract_phone_from_html(
        soup_empty,
        json_ld=[{"telephone": "+1-415-555-0199"}],
        country_code="us",
    )
    assert phone_jsonld is not None and "415" in phone_jsonld


def test_extract_address_from_jsonld():
    assert extract_address_from_jsonld([{"address": "10 Downing Street, London"}]) == "10 Downing Street, London"
    structured = [
        {
            "address": {
                "streetAddress": "350 Fifth Ave",
                "addressLocality": "New York",
                "addressRegion": "NY",
                "postalCode": "10118",
            }
        }
    ]
    assert extract_address_from_jsonld(structured) == "350 Fifth Ave, New York, NY, 10118"
    assert extract_address_from_jsonld([{"name": "No Address"}]) is None


def test_discover_target_subpages():
    html = """
    <html><body>
      <a href="/contact-us">Contact Us</a>
      <a href="/about">About</a>
      <a href="/privacy-policy">Privacy</a>
      <a href="https://external.example.org/contact">External</a>
      <a href="mailto:info@acme.com">Email</a>
      <a href="#top">Top</a>
    </body></html>
    """
    soup = BeautifulSoup(html, "html.parser")
    pages = discover_target_subpages(soup, "https://acme.com/", max_subpages=5)
    assert "https://acme.com/contact-us" in pages
    assert "https://acme.com/about" in pages
    assert all("external.example.org" not in p for p in pages)
    assert pages[0] == "https://acme.com/contact-us"


def test_is_info_complete():
    lead_complete = LeadItem(
        place_id="p1",
        name="Acme",
        phone="+1-555-0100",
        website_status="Has Own Website",
        social_links=SocialLinks(linkedin="https://linkedin.com/company/acme"),
    )
    assert is_info_complete(lead_complete, {"hello@acme.com"}, "https://acme.com") is True
    # Missing domain email
    assert is_info_complete(lead_complete, {"hello@gmail.com"}, "https://acme.com") is False
    # Missing phone
    lead_no_phone = LeadItem(
        place_id="p2",
        name="Acme",
        phone=None,
        website_status="Has Own Website",
        social_links=SocialLinks(facebook="https://facebook.com/acme"),
    )
    assert is_info_complete(lead_no_phone, {"hello@acme.com"}, "https://acme.com") is False


# ---------------------------------------------------------------------------
# 5. proxy_manager
# ---------------------------------------------------------------------------


def test_proxy_manager_lifecycle_and_job_stats(monkeypatch, tmp_path):
    stored_custom: list[str] = []

    monkeypatch.setattr(proxy_manager, "_load_custom_proxies", lambda: list(stored_custom))
    monkeypatch.setattr(
        proxy_manager,
        "_save_custom_proxies",
        lambda items: stored_custom.__setitem__(slice(None), list(items)),
    )

    mgr = proxy_manager.ProxyManager(
        source=[],
        proxy_file=str(tmp_path / "missing_proxies.txt"),
        use_persisted_custom=True,
    )

    # Empty pool -> direct fallback
    plan_empty = mgr.get_execution_plan(desired_workers=10)
    assert plan_empty["mode"] == "direct"
    assert plan_empty["active_workers"] <= 3
    assert plan_empty["healthy_proxies"] == 0

    # Add proxies (2 valid, 1 invalid)
    res = mgr.add_proxies(
        "http://user1:pass1@1.2.3.4:8080\nhttp://user2:pass2@5.6.7.8:8080\nnot_a_proxy",
        mode="replace",
        auto_check=False,
    )
    assert res["added"] == 2
    assert res["invalid"] == 1
    assert res["total"] == 2

    snap = mgr.get_snapshot()
    assert snap["total"] == 2
    assert snap["untested"] == 2
    assert snap["execution_mode"] == "proxy"

    plan_proxy = mgr.get_execution_plan(desired_workers=10)
    assert plan_proxy["mode"] == "proxy"
    assert plan_proxy["active_workers"] == 2

    # 1. Single temporary error puts proxy in cooldown, then revive restores it
    ep = mgr.acquire()
    assert ep is not None
    mgr.mark_failed(ep, reason="HTTP 429 rate limit", http_status=429)
    mgr.release(ep)
    assert mgr.get_snapshot()["cooldown"] == 1
    revived = mgr.revive_proxies()
    assert revived == 2
    assert mgr.get_snapshot()["untested"] == 2

    # 2. Repeated failures (or 407 auth/dead error) auto-remove the broken proxy from memory & SQLite
    ep_bad = mgr.acquire()
    assert ep_bad is not None
    mgr.mark_failed(ep_bad, reason="407 auth failed", http_status=407)
    mgr.release(ep_bad)
    assert mgr.get_snapshot()["total"] == 1

    # Remaining proxy removed after MAX_CONSECUTIVE_FAILURES consecutive errors
    ep_repeat = mgr.acquire()
    assert ep_repeat is not None
    for _ in range(proxy_manager.MAX_CONSECUTIVE_FAILURES):
        mgr.mark_failed(ep_repeat, reason="timeout")
    mgr.release(ep_repeat)
    assert mgr.get_snapshot()["total"] == 0

    # Re-add one proxy to test manual remove & clear
    mgr.add_proxies("5.6.7.8:8080:u3:p3\n9.9.9.9:8080:u4:p4", mode="replace", auto_check=False)
    assert mgr.get_snapshot()["total"] == 2

    # Remove one proxy by id
    first_id = mgr.get_snapshot()["proxies"][0]["id"]
    assert mgr.remove_proxy(first_id) is True
    assert mgr.remove_proxy("nonexistent-id") is False
    assert mgr.get_snapshot()["total"] == 1

    # Clear custom proxies
    cleared = mgr.clear_custom_proxies()
    assert cleared == 1
    assert mgr.get_snapshot()["total"] == 0

    # Per-job proxy audit
    job_id = "test-job-proxy-audit-v2"
    proxy_manager.record_job_proxy_event(job_id, "px-1", "1.2.3.4:8080", mode="proxy", ok=True)
    proxy_manager.record_job_proxy_event(job_id, "px-1", "1.2.3.4:8080", mode="proxy", ok=False, blocked=True, reason="429")
    stats = proxy_manager.get_job_proxy_stats(job_id)
    assert stats["summary"]["total_requests"] >= 2
    assert stats["summary"]["blocked_count"] >= 1
    assert len(stats["used_proxies"]) >= 1
    assert len(stats["blocked_proxies"]) >= 1


# ---------------------------------------------------------------------------
# 6. security
# ---------------------------------------------------------------------------


def test_is_weak_password():
    assert security.is_weak_password("12345") is True
    assert security.is_weak_password("password") is True
    assert security.is_weak_password("aaaaaa") is True
    assert security.is_weak_password("X9$kL2!mPq7z") is False


def test_verify_real_email_domain_blocks_disposable():
    res_disp = security.verify_real_email_domain("user@mailinator.com")
    assert res_disp["valid"] is False
    res_disp2 = security.verify_real_email_domain("spam@10minutemail.com")
    assert res_disp2["valid"] is False
    res_bad = security.verify_real_email_domain("not-an-email")
    assert res_bad["valid"] is False


def test_bootstrap_admin_password_once(monkeypatch):
    stored: dict[str, str | None] = {"hash": None}
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.setattr(security.user_store, "get_admin_password_hash", lambda: stored["hash"])
    monkeypatch.setattr(
        security.user_store,
        "set_admin_password_hash_once",
        lambda h: (stored.__setitem__("hash", h) or True) if stored["hash"] is None else False,
    )
    monkeypatch.setattr(security.temp_store, "get_admin_password_hash_sync", lambda: stored["hash"])
    monkeypatch.setattr(security.temp_store, "set_admin_password_hash_once_sync", lambda h: True)

    assert security.is_admin_password_configured() is False
    assert security.bootstrap_admin_password("short")["ok"] is False
    assert security.bootstrap_admin_password("12345678")["ok"] is False

    ok_res = security.bootstrap_admin_password("StrongAdmin!2026")
    assert ok_res["ok"] is True
    assert security.is_admin_password_configured() is True

    # Second bootstrap attempt must fail with 409
    second_res = security.bootstrap_admin_password("AnotherStrong!2026")
    assert second_res["ok"] is False
    assert second_res["status"] == 409


# ---------------------------------------------------------------------------
# 7. FastAPI TestClient endpoints
# ---------------------------------------------------------------------------


def test_fastapi_v2_endpoints(monkeypatch, tmp_path):
    stored_custom: list[str] = []
    monkeypatch.setattr(proxy_manager, "_load_custom_proxies", lambda: list(stored_custom))
    monkeypatch.setattr(
        proxy_manager,
        "_save_custom_proxies",
        lambda items: stored_custom.__setitem__(slice(None), list(items)),
    )
    isolated_mgr = proxy_manager.ProxyManager(
        source=[],
        proxy_file=str(tmp_path / "missing_proxies.txt"),
        use_persisted_custom=True,
    )
    monkeypatch.setattr("backend.main.get_proxy_manager", lambda: isolated_mgr)

    client = TestClient(app)

    # /health
    r_health = client.get("/health")
    assert r_health.status_code == 200
    h_data = r_health.json()
    assert h_data["status"] == "active"
    assert "neon_connected" in h_data
    assert "database_connected" in h_data
    assert "storage" in h_data

    # /api/auth/config
    r_cfg = client.get("/api/auth/config")
    assert r_cfg.status_code == 200
    assert r_cfg.json().get("mx_verification") is True

    # /api/admin/bootstrap-status
    r_bs = client.get("/api/admin/bootstrap-status")
    assert r_bs.status_code == 200
    bs_data = r_bs.json()
    assert "needs_setup" in bs_data
    assert "admin_username" in bs_data

    # Admin auth guard on proxy endpoints
    assert client.get("/api/admin/proxies").status_code in (401, 403)

    token = security.issue_admin_token()
    headers = {"Authorization": f"Bearer {token}"}

    # GET /api/admin/proxies
    r_px_list = client.get("/api/admin/proxies", headers=headers)
    assert r_px_list.status_code == 200
    assert r_px_list.json()["total"] == 0

    # POST /api/admin/proxies
    r_px_add = client.post(
        "/api/admin/proxies",
        headers=headers,
        json={"proxies": "http://u:p@10.20.30.40:8000", "mode": "replace", "auto_check": False},
    )
    assert r_px_add.status_code == 200
    add_data = r_px_add.json()
    assert add_data["added"] == 1
    proxy_id = add_data["snapshot"]["proxies"][0]["id"]

    # POST /api/admin/proxies/revive
    r_px_revive = client.post("/api/admin/proxies/revive", headers=headers)
    assert r_px_revive.status_code == 200
    assert r_px_revive.json()["revived"] == 1

    # GET /api/admin/diagnostics (proxy_pool)
    r_diag = client.get("/api/admin/diagnostics", headers=headers)
    assert r_diag.status_code == 200
    diag_data = r_diag.json()
    assert "proxy_pool" in diag_data
    assert diag_data["proxy_pool"]["count"] == 1
    assert "healthy" in diag_data["proxy_pool"]
    assert "active_workers" in diag_data["proxy_pool"]
    assert "execution_mode" in diag_data["proxy_pool"]

    # DELETE /api/admin/proxies/{proxy_id}
    r_px_del = client.delete(f"/api/admin/proxies/{proxy_id}", headers=headers)
    assert r_px_del.status_code == 200
    assert r_px_del.json()["removed"] is True

    # DELETE /api/admin/proxies
    client.post(
        "/api/admin/proxies",
        headers=headers,
        json={"proxies": "http://u:p@11.22.33.44:8000", "mode": "replace", "auto_check": False},
    )
    r_px_clr = client.delete("/api/admin/proxies", headers=headers)
    assert r_px_clr.status_code == 200
    assert r_px_clr.json()["cleared"] == 1
