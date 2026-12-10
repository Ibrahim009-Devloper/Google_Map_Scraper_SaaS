from fastapi.testclient import TestClient
from backend import temp_store
from agent.schemas import LeadItem
from agent.planner import create_offline_fallback_plan
from agent.web_enricher import enrich_single_lead


def test_planner_multistep_prompt_enables_seo_but_keeps_bulk_pagespeed_and_pagerank_off():
    prompt = (
        "Find restaurants in London that offer food delivery through their own websites. "
        "Analyse their websites, identify weaknesses or missing features, and check for SEO issues."
    )
    plan = create_offline_fallback_plan(prompt, skip_geocode=True)
    assert plan.keywords == ["Restaurant"]
    assert plan.enrichment.enabled is True
    assert plan.enrichment.audit_seo is True
    # Revision #1: NEVER auto-run PageSpeed or Open PageRank on bulk scrapes!
    assert plan.enrichment.seo_run_pagespeed is False
    assert plan.enrichment.seo_run_open_pagerank is False
    assert plan.website_intelligence.enabled is True


def test_web_enricher_skips_seo_audit_when_website_intel_discards_lead(monkeypatch):
    seo_called = {"count": 0}

    def fake_audit(*args, **kwargs):
        seo_called["count"] += 1
        raise AssertionError("SEO audit must NOT run on discarded Website Intelligence leads!")

    monkeypatch.setattr("backend.seo_audit.auditor.audit_single_business", fake_audit)
    monkeypatch.setattr(
        "agent.web_enricher.fetch_html_with_headers",
        lambda url, timeout=3.5: ("<html><body><h1>Plain Brochure</h1></body></html>", {"strict-transport-security": "max-age=31536000"}),
    )

    lead = LeadItem(
        place_id="p_disc",
        name="No Delivery Bistro",
        website_status="Has Own Website",
        website_url="https://nodelivery.co.uk",
    )
    enrich_single_lead(
        lead,
        country_code="gb",
        extract_email_opt=False,
        extract_social_opt=False,
        detect_cms_opt=False,
        audit_seo_opt=True,
        website_intel_hook=lambda l, h, hdrs: "discarded",
    )
    assert seo_called["count"] == 0
    assert lead.seo_report is None


def test_on_demand_full_audit_caches_in_temp_leads_and_pdf_makes_zero_recrawl(tmp_path, monkeypatch):
    import backend.main as main_mod
    import backend.seo_audit.routes as routes_mod
    from backend.seo_audit.models import SEOReport, AuditIssue

    db_file = tmp_path / "pdf_cache.db"
    monkeypatch.setattr(temp_store, "TEMP_DB_PATH", db_file)
    temp_store.init_db_sync()
    temp_store.create_job_sync("job_pdf_1", "uid_1", True, "Restaurants in London")
    temp_store.save_temp_leads_batch_sync(
        "job_pdf_1",
        [
            LeadItem(
                place_id="pl_pdf_1",
                name="Soho Curry House",
                category="Restaurant",
                website_status="Has Own Website",
                website_url="https://sohocurry.example.com",
            )
        ],
    )

    audit_calls = {"count": 0}

    def fake_audit(audit_input, **kwargs):
        audit_calls["count"] += 1
        return SEOReport(
            url=audit_input.url,
            final_url=audit_input.url,
            http_status_summary="200 OK",
            ssl_status="Valid HTTPS",
            server_response_ttfb="0.22s",
            seo_health_score=74,
            opportunity_score=26,
            lead_pitch_priority="Medium Priority",
            extracted_title="Soho Curry House",
            extracted_h1="Best Indian in Soho",
            word_count=620,
            pages_crawled=18,
            deep_crawl_completed=True,
            broken_links_count=2,
            redirect_chains_count=1,
            security_headers_score=50,
            pagespeed_data={"mobile_score": 68, "desktop_score": 89, "status": "Completed"},
            open_pagerank_data={"page_rank_decimal": 4.2, "status": "Completed"},
            issues={
                "broken_internal_links": AuditIssue(
                    check_name="Broken Internal Links (4xx/5xx)",
                    audit_status="Fail",
                    priority="Critical",
                    severity="Critical",
                    evidence="2 broken links",
                    recommended_fix="Fix 404 links",
                )
            },
            work_queue=[
                {
                    "check_key": "broken_internal_links",
                    "title": "Broken Internal Links (4xx/5xx)",
                    "severity": "Critical",
                    "status": "Fail",
                    "affected_count": 2,
                    "affected_urls": ["https://sohocurry.example.com/old-menu"],
                    "evidence": "2 broken links",
                    "how_to_fix": "Fix 404 links",
                }
            ],
            icebreaker_hook="Noticed 2 broken links on your menu.",
        )

    monkeypatch.setattr(routes_mod, "audit_single_business", fake_audit)
    monkeypatch.setattr(routes_mod, "_require_public_url", lambda u: u)

    client = TestClient(main_mod.app)
    # 1st click: runs on-demand full audit (20 pages + PageSpeed + Open PageRank) and caches in temp_leads
    r1 = client.post(
        "/api/seo-audit/company",
        json={
            "job_id": "job_pdf_1",
            "place_id": "pl_pdf_1",
            "run_pagespeed": True,
            "run_open_pagerank": True,
            "max_pages": 20,
        },
    )
    assert r1.status_code == 200
    assert audit_calls["count"] == 1
    assert r1.json()["seo_report"]["pages_crawled"] == 18

    # 2nd click on same lead: MUST hit cached full audit in temp_leads (0 repeat calls!)
    r2 = client.post(
        "/api/seo-audit/company",
        json={
            "job_id": "job_pdf_1",
            "place_id": "pl_pdf_1",
            "run_pagespeed": True,
            "run_open_pagerank": True,
            "max_pages": 20,
        },
    )
    assert r2.status_code == 200
    assert audit_calls["count"] == 1

    # Direct PDF export via job_id + place_id: MUST reuse cached SEOReport with 0 re-crawl!
    r_pdf = client.post(
        "/api/seo-audit/export-pdf",
        json={"job_id": "job_pdf_1", "place_id": "pl_pdf_1", "business_name": "Soho Curry House"},
    )
    assert r_pdf.status_code == 200
    assert r_pdf.content.startswith(b"%PDF-")
    assert audit_calls["count"] == 1


def test_audit_single_business_populates_open_seo_pages_and_work_queue_without_typeerror():
    from backend.seo_audit.auditor import audit_single_business, clear_domain_cache
    from backend.seo_audit.models import AuditInput

    clear_domain_cache()
    html = (
        "<html><head><title>Soho Bakery</title></head>"
        "<body><h1>Fresh Bread in Soho</h1><p>" + ("Fresh artisan bread baked daily in London. " * 15) + "</p></body></html>"
    )
    rep = audit_single_business(
        AuditInput(url="https://sohobakery.example.com", business_name="Soho Bakery", max_pages=1),
        cached_html=html,
        cached_headers={"content-type": "text/html"},
        deep_crawl=False,
        use_cache=False,
    )
    assert rep.pages_crawled == 1
    assert isinstance(rep.work_queue, list)
    assert len(rep.work_queue) >= 1
    assert rep.security_headers_score == 0
    # Legacy alias keys must not duplicate entries in work_queue
    keys = [item["check_key"] for item in rep.work_queue]
    assert "website_speed" not in keys
    assert "canonical_robots" not in keys
    assert "contact_maps_embed" not in keys
