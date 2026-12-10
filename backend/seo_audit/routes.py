"""
FastAPI Routes for On-Demand Local SEO Audits, Grounded AI Reports,
and White-Label PDF Export Engine.
"""

import io
import re
import json
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Header, HTTPException, Response, status
from pydantic import BaseModel, Field

from backend.seo_audit.models import (
    AuditInput,
    SEOReport,
    AuditSectionConfig,
    AgencyBranding,
    CompetitorComparison,
    PageSpeedResult,
    ActionPlanItem,
    AIAuditReport,
    GenerateReportRequest,
    ExportPdfRequest,
)
from backend.seo_audit.auditor import audit_single_business, audit_bulk_businesses
from backend.seo_audit.ai_report import generate_ai_audit_report
from backend.seo_audit.pdf_exporter import generate_audit_pdf
from backend.seo_audit.fetcher import validate_public_http_url, SSRFBlockedError
from backend import security

router = APIRouter(prefix="", tags=["SEO Audit"])


def _require_public_url(url: str) -> str:
    """Fix #1: reject user-supplied URLs that target internal/private hosts (SSRF)."""
    try:
        return validate_public_http_url(url)
    except SSRFBlockedError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"URL is not allowed: {exc}",
        )


class PageSpeedRequest(BaseModel):
    url: str


def _init_branding_table():
    """Ensures agency branding SQLite table exists in local temp store."""
    try:
        from backend.temp_store import get_sync_connection
        with get_sync_connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS agency_branding (
                    id TEXT PRIMARY KEY,
                    data_json TEXT NOT NULL,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                );
            """)
            conn.commit()
    except Exception:
        pass


def _get_saved_branding() -> AgencyBranding:
    """Retrieves saved agency branding profile from SQLite or returns default."""
    _init_branding_table()
    try:
        from backend.temp_store import get_sync_connection
        with get_sync_connection() as conn:
            row = conn.execute("SELECT data_json FROM agency_branding WHERE id = 'default'").fetchone()
            if row and row[0]:
                return AgencyBranding.model_validate_json(row[0])
    except Exception:
        pass
    return AgencyBranding()


def _save_branding(branding: AgencyBranding) -> AgencyBranding:
    """Persists agency branding profile into SQLite."""
    _init_branding_table()
    try:
        from backend.temp_store import get_sync_connection
        with get_sync_connection() as conn:
            conn.execute(
                "INSERT INTO agency_branding (id, data_json, updated_at) VALUES ('default', ?, CURRENT_TIMESTAMP) "
                "ON CONFLICT(id) DO UPDATE SET data_json = excluded.data_json, updated_at = CURRENT_TIMESTAMP",
                (branding.model_dump_json(),)
            )
            conn.commit()
    except Exception:
        pass
    return branding


def _persist_seo_report_to_temp_lead(job_id: Optional[str], place_id: Optional[str], report: SEOReport) -> bool:
    """Persists an SEOReport onto the matching lead_json row in temp_leads."""
    if not job_id or not place_id:
        return False
    try:
        from backend.temp_store import get_sync_connection
        with get_sync_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT lead_json FROM temp_leads WHERE job_id = ? AND place_id = ?",
                (job_id, place_id),
            )
            row = cursor.fetchone()
            if row:
                lead_dict = json.loads(row[0])
                lead_dict["seo_report"] = report.model_dump()
                cursor.execute(
                    "UPDATE temp_leads SET lead_json = ? WHERE job_id = ? AND place_id = ?",
                    (json.dumps(lead_dict, ensure_ascii=False), job_id, place_id),
                )
                conn.commit()
                return True
    except Exception:
        pass
    return False


def _load_temp_lead(job_id: Optional[str], place_id: Optional[str]) -> Dict[str, Any]:
    """Loads a lead_json dict from temp_leads if present."""
    if not job_id or not place_id:
        return {}
    try:
        from backend.temp_store import get_sync_connection
        with get_sync_connection() as conn:
            row = conn.execute(
                "SELECT lead_json FROM temp_leads WHERE job_id = ? AND place_id = ?",
                (job_id, place_id),
            ).fetchone()
            if row and row[0]:
                return json.loads(row[0])
    except Exception:
        pass
    return {}


def _build_ai_report_from_cached_seo(
    seo_report: SEOReport,
    *,
    business_name: str,
    category: str = "",
    location: str = "",
    branding: Optional[AgencyBranding] = None,
) -> AIAuditReport:
    """Constructs a complete AIAuditReport directly from a cached SEOReport with zero re-crawl."""
    critical_issues: List[str] = []
    warnings: List[str] = []
    passed_checks: List[str] = []
    explanations: List[Dict[str, str]] = []
    action_plan: List[ActionPlanItem] = []

    _legacy_aliases = {"website_speed", "canonical_robots", "contact_maps_embed"}
    for key, issue in (seo_report.issues or {}).items():
        if key in _legacy_aliases:
            continue
        status_low = (issue.audit_status or "").lower()
        sev_low = (issue.severity or issue.priority or "").lower()
        line = f"{issue.check_name}: {issue.evidence}" if issue.evidence else issue.check_name
        if status_low == "pass":
            passed_checks.append(line)
        elif status_low == "fail" or sev_low == "critical":
            critical_issues.append(line)
            explanations.append({
                "check": issue.check_name,
                "impact": f"High-impact SEO or conversion gap ({issue.priority or 'Critical'}).",
                "recommendation": issue.recommended_fix or "Resolve this issue promptly.",
            })
            action_plan.append(ActionPlanItem(
                title=issue.check_name,
                timeframe="Quick Win (1-7 Days)",
                priority="Critical",
                category="Technical & On-Page SEO",
                impact=issue.recommended_fix or "Immediate ranking and conversion uplift",
                description=issue.evidence or "",
            ))
        elif status_low in ("warning", "info") or sev_low in ("high", "medium", "warning"):
            warnings.append(line)
            explanations.append({
                "check": issue.check_name,
                "impact": "Moderate SEO or conversion optimization opportunity.",
                "recommendation": issue.recommended_fix or "Address to improve search visibility.",
            })
            action_plan.append(ActionPlanItem(
                title=issue.check_name,
                timeframe="Medium-Term (2-4 Weeks)",
                priority="High" if sev_low == "high" else "Medium",
                category="Site Optimization",
                impact=issue.recommended_fix or "Improved crawlability and rankings",
                description=issue.evidence or "",
            ))

    ps_obj = None
    if seo_report.pagespeed_data and isinstance(seo_report.pagespeed_data, dict):
        try:
            ps_obj = PageSpeedResult(**seo_report.pagespeed_data)
        except Exception:
            ps_obj = None

    score_label = f"{seo_report.seo_health_score}/100" if seo_report.seo_health_score is not None else "N/A"
    summary_parts = [
        f"Automated Open-SEO deep audit for {business_name} ({seo_report.final_url or seo_report.url}) "
        f"crawled {seo_report.pages_crawled} page(s) and recorded an SEO Health Score of {score_label}.",
        f"Identified {len(critical_issues)} critical issue(s), {len(warnings)} warning(s), and {len(passed_checks)} passed check(s).",
    ]
    if seo_report.icebreaker_hook:
        summary_parts.append(seo_report.icebreaker_hook)

    limitations: List[str] = []
    if seo_report.is_js_rendered:
        limitations.append("Site appears to be JavaScript/SPA rendered; static HTML checks are partial.")
    if not ps_obj or ps_obj.mobile_score is None:
        limitations.append("Google PageSpeed Insights metrics were unavailable or not requested.")
    if not seo_report.open_pagerank_data or seo_report.open_pagerank_data.get("page_rank_decimal") is None:
        limitations.append("Open PageRank domain authority was unavailable or not configured.")

    return AIAuditReport(
        business_name=business_name or "Target Business",
        category=category or "Local Business",
        website_url=seo_report.url,
        audited_url=seo_report.final_url or seo_report.url,
        location=location or "Local Market",
        audit_date=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        seo_health_score=seo_report.seo_health_score,
        audit_scope=[
            f"Multi-Page Crawl ({seo_report.pages_crawled} pages)",
            "Technical & Security Headers",
            "On-Page & Local SEO",
            "Conversion & Tracking Signals",
        ],
        executive_summary=" ".join(summary_parts),
        critical_issues=critical_issues,
        warnings=warnings,
        passed_checks=passed_checks,
        plain_english_explanations=explanations,
        action_plan=action_plan[:10],
        pagespeed_data=ps_obj,
        data_limitations=limitations,
        branding=branding,
        raw_seo_report=seo_report,
    )


class CompanySeoAuditRequest(BaseModel):
    """Post-scrape single-company SEO audit request (accepts job_id+place_id or direct url)."""
    job_id: Optional[str] = None
    place_id: Optional[str] = None
    url: Optional[str] = None
    business_name: Optional[str] = None
    category: Optional[str] = None
    city: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    rating: Optional[float] = None
    reviews_count: Optional[int] = None
    # Quota-limited external APIs (strictly opt-in, default False)
    run_pagespeed: bool = Field(default=False, description="Opt-in: Google PageSpeed Insights API")
    run_open_pagerank: bool = Field(default=False, description="Opt-in: Open PageRank API")
    run_ai_report: bool = Field(default=False, description="Opt-in: LLM AI Executive Report")
    max_pages: Optional[int] = Field(default=20, ge=1, le=25, description="On-demand deep crawl page limit (1-25)")


class CompanySeoAuditResponse(BaseModel):
    """Response for single-company post-scrape SEO audit."""
    seo_report: SEOReport
    ai_report: Optional[AIAuditReport] = None
    persisted_to_job: bool = False


@router.get("/seo-audit/options", summary="List available SEO checks and quota-limited opt-in flags")
def get_seo_audit_options() -> Dict[str, Any]:
    """Returns free unlimited HTML checks vs quota-limited API options for frontend controls."""
    return {
        "free_checks": [
            "final_url_status", "ssl_redirect", "server_response_ttfb",
            "meta_robots", "canonical_tag", "robots_sitemap",
            "title_tag", "meta_description", "h1_status", "heading_hierarchy",
            "word_count", "content_bloat", "image_alt", "social_og_tags",
            "mobile_friendly", "local_keywords", "schema_markup",
            "nap_consistency", "maps_embed", "gbp_category_alignment",
            "ads_and_tracking", "inner_pages", "icebreaker_hook",
        ],
        "quota_limited_options": [
            {
                "key": "run_pagespeed",
                "label": "Google PageSpeed Insights (Mobile & Desktop Core Web Vitals)",
                "default": False,
            },
            {
                "key": "run_open_pagerank",
                "label": "Open PageRank (Domain Authority Score)",
                "default": False,
            },
            {
                "key": "run_ai_report",
                "label": "AI Executive Summary & Action Plan (LLM Quota)",
                "default": False,
            },
        ],
        "excluded": ["google_search_console_keyword_research"],
    }


@router.post("/seo-audit", response_model=SEOReport, summary="Audit a single business website")
def seo_audit_endpoint(payload: AuditInput) -> SEOReport:
    """Performs an on-demand Local SEO audit for a single business website."""
    if not payload.url or not payload.url.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A valid website URL is required for SEO audit.",
        )
    payload.url = _require_public_url(payload.url)
    report = audit_single_business(payload)
    _persist_seo_report_to_temp_lead(payload.job_id, payload.place_id, report)
    return report


@router.post("/seo-audit/company", response_model=CompanySeoAuditResponse, summary="Post-scrape single-company SEO audit")
def seo_audit_company_endpoint(payload: CompanySeoAuditRequest) -> CompanySeoAuditResponse:
    """
    Runs a deep SEO audit for a single scraped company (via job_id + place_id)
    or a direct URL, with explicit opt-in flags for quota-limited APIs.
    Reuses cached deep-crawl SEOReport in temp_leads to avoid repeat crawls/API calls.
    """
    lead_data: Dict[str, Any] = _load_temp_lead(payload.job_id, payload.place_id)

    target_url = (payload.url or lead_data.get("website_url") or "").strip()
    if not target_url:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Target company has no website URL (provide url or a scraped lead with website_url).",
        )
    target_url = _require_public_url(target_url)

    eff_max_pages = payload.max_pages if payload.max_pages is not None else 20

    # Check temp_leads cache first so repeat clicks make 0 re-crawl and 0 API calls
    cached_raw = lead_data.get("seo_report")
    if isinstance(cached_raw, dict):
        try:
            cached_seo = SEOReport.model_validate(cached_raw)
            needs_deep = eff_max_pages >= 15
            has_deep = (not needs_deep) or bool(cached_seo.deep_crawl_completed)
            has_ps = (not payload.run_pagespeed) or bool(cached_seo.pagespeed_data)
            has_opr = (not payload.run_open_pagerank) or bool(cached_seo.open_pagerank_data)
            if has_deep and has_ps and has_opr:
                ai_rep = None
                if payload.run_ai_report:
                    ai_rep = _build_ai_report_from_cached_seo(
                        cached_seo,
                        business_name=payload.business_name or lead_data.get("name") or "Target Business",
                        category=payload.category or lead_data.get("category") or "",
                        location=payload.city or lead_data.get("neighborhood") or "",
                        branding=_get_saved_branding(),
                    )
                return CompanySeoAuditResponse(
                    seo_report=cached_seo,
                    ai_report=ai_rep,
                    persisted_to_job=True,
                )
        except Exception:
            pass

    audit_input = AuditInput(
        url=target_url,
        business_name=payload.business_name or lead_data.get("name"),
        category=payload.category or lead_data.get("category"),
        city=payload.city or lead_data.get("neighborhood"),
        phone=payload.phone or lead_data.get("phone"),
        address=payload.address or lead_data.get("address"),
        rating=payload.rating if payload.rating is not None else lead_data.get("rating"),
        reviews_count=payload.reviews_count if payload.reviews_count is not None else lead_data.get("reviews_count"),
        job_id=payload.job_id,
        place_id=payload.place_id,
        run_pagespeed=payload.run_pagespeed,
        run_open_pagerank=payload.run_open_pagerank,
        run_ai_report=payload.run_ai_report,
        max_pages=eff_max_pages,
    )

    wi_raw = lead_data.get("website_intel")
    homepage_signals = wi_raw.get("signals") if isinstance(wi_raw, dict) and isinstance(wi_raw.get("signals"), dict) else None

    report = audit_single_business(
        audit_input,
        run_pagespeed=payload.run_pagespeed,
        run_open_pagerank=payload.run_open_pagerank,
        homepage_signals=homepage_signals,
        max_pages=eff_max_pages,
        crawl_budget_sec=15.0 if eff_max_pages >= 15 else 6.0,
    )
    persisted = _persist_seo_report_to_temp_lead(payload.job_id, payload.place_id, report)

    ai_rep = None
    if payload.run_ai_report:
        sections = AuditSectionConfig(
            pagespeed_mobile=payload.run_pagespeed,
            open_pagerank=payload.run_open_pagerank,
            ai_summary=True,
        )
        ps_obj = None
        if report.pagespeed_data and isinstance(report.pagespeed_data, dict):
            try:
                ps_obj = PageSpeedResult(**report.pagespeed_data)
            except Exception:
                ps_obj = None
        ai_rep = generate_ai_audit_report(
            audit_input=audit_input,
            sections=sections,
            branding=_get_saved_branding(),
            pagespeed=ps_obj,
        )

    return CompanySeoAuditResponse(
        seo_report=report,
        ai_report=ai_rep,
        persisted_to_job=persisted,
    )


@router.post("/seo-audit/bulk", response_model=List[SEOReport], summary="Audit multiple business websites in bulk")
def seo_audit_bulk_endpoint(payload: List[AuditInput]) -> List[SEOReport]:
    """Performs concurrent on-demand Local SEO audits for a batch of business websites."""
    if not payload:
        return []
    for item in payload:
        if item.url and item.url.strip():
            item.url = _require_public_url(item.url)
    return audit_bulk_businesses(payload)


@router.post("/seo-audit/generate-report", response_model=AIAuditReport, summary="Generate client-ready Grounded AI Audit Report")
def generate_report_endpoint(payload: GenerateReportRequest) -> AIAuditReport:
    """Generates an evidence-backed, client-ready agency AI audit report with custom section selection."""
    audit_input = payload.audit_input
    if audit_input is not None and audit_input.url:
        audit_input.url = _require_public_url(audit_input.url)
    if audit_input is None:
        if not payload.url:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A valid website URL or audit_input is required to generate report.",
            )
        audit_input = AuditInput(
            url=_require_public_url(payload.url),
            business_name=payload.business_name,
            category=payload.category,
            city=payload.city,
            target_city=payload.target_city,
            phone=payload.phone,
            address=payload.address,
            rating=payload.rating,
            reviews_count=payload.reviews_count,
            job_id=payload.job_id,
            place_id=payload.place_id,
            max_pages=payload.max_pages,
        )

    sections = payload.sections or AuditSectionConfig()
    branding = payload.branding or _get_saved_branding()

    competitors = None
    if sections.competitor_research and audit_input.place_id:
        competitors = get_competitors_endpoint(audit_input.place_id)

    pagespeed = None
    if sections.pagespeed_mobile:
        pagespeed = run_pagespeed_endpoint(PageSpeedRequest(url=audit_input.url))

    return generate_ai_audit_report(
        audit_input=audit_input,
        sections=sections,
        branding=branding,
        competitors=competitors,
        pagespeed=pagespeed,
    )


@router.post("/seo-audit/export-pdf", summary="Export White-Label Agency Branded PDF Report")
def export_pdf_endpoint(payload: ExportPdfRequest):
    """Exports a client-ready, white-label branded PDF report using pure ReportLab."""
    branding = payload.branding or _get_saved_branding()

    if payload.report_data:
        report = payload.report_data
        branding = payload.branding or report.branding or branding
    else:
        cached_seo: Optional[SEOReport] = payload.raw_seo_report
        lead_data: Dict[str, Any] = {}
        if cached_seo is None and payload.job_id and payload.place_id:
            lead_data = _load_temp_lead(payload.job_id, payload.place_id)
            if isinstance(lead_data.get("seo_report"), dict):
                try:
                    cached_seo = SEOReport.model_validate(lead_data["seo_report"])
                except Exception:
                    cached_seo = None

        if cached_seo is not None:
            report = _build_ai_report_from_cached_seo(
                cached_seo,
                business_name=payload.business_name or lead_data.get("name") or "Target Business",
                category=payload.category or lead_data.get("category") or "",
                location=payload.city or lead_data.get("neighborhood") or "",
                branding=branding,
            )
        else:
            audit_input = payload.audit_input
            if audit_input is None:
                target_url = (payload.url or lead_data.get("website_url") or "").strip()
                if not target_url:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="A valid website URL, audit_input, raw_seo_report, or cached job_id+place_id is required for PDF export.",
                    )
                audit_input = AuditInput(
                    url=_require_public_url(target_url),
                    business_name=payload.business_name or lead_data.get("name"),
                    category=payload.category or lead_data.get("category"),
                    city=payload.city or lead_data.get("neighborhood"),
                    target_city=payload.target_city,
                    phone=payload.phone or lead_data.get("phone"),
                    address=payload.address or lead_data.get("address"),
                    rating=payload.rating if payload.rating is not None else lead_data.get("rating"),
                    reviews_count=payload.reviews_count if payload.reviews_count is not None else lead_data.get("reviews_count"),
                    job_id=payload.job_id,
                    place_id=payload.place_id,
                )

            sections = payload.sections or AuditSectionConfig()

            competitors = None
            if sections.competitor_research and audit_input.place_id:
                competitors = get_competitors_endpoint(audit_input.place_id)

            pagespeed = None
            if sections.pagespeed_mobile:
                pagespeed = run_pagespeed_endpoint(PageSpeedRequest(url=audit_input.url))

            report = generate_ai_audit_report(
                audit_input=audit_input,
                sections=sections,
                branding=branding,
                competitors=competitors,
                pagespeed=pagespeed,
            )

    pdf_bytes = generate_audit_pdf(report, branding=branding)
    safe_name = re.sub(r"[^a-zA-Z0-9_\-]", "_", report.business_name or "Audit_Report").strip("_")
    filename = f"{safe_name}_SEO_Audit.pdf"

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename=\"{filename}\"",
            "Content-Type": "application/pdf",
        },
    )


@router.get("/seo-audit/competitors/{place_id}", response_model=List[CompetitorComparison], summary="Get Top 3 local competitor comparison")
def get_competitors_endpoint(place_id: str) -> List[CompetitorComparison]:
    """Retrieves structured side-by-side local competitor comparisons for a target business."""
    # Attempt to import and call competitor module if implemented
    try:
        from backend.seo_audit import competitor as comp_module
        if hasattr(comp_module, "get_competitors_for_place_id"):
            res = comp_module.get_competitors_for_place_id(place_id)
            if res:
                return res
        elif hasattr(comp_module, "find_top_competitors"):
            res = comp_module.find_top_competitors(place_id)
            if res:
                return res
    except Exception:
        pass

    # Fallback to scanning local SQLite temp store
    competitors = []
    try:
        from backend.temp_store import get_sync_connection
        with get_sync_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT lead_json FROM temp_leads WHERE place_id = ?", (place_id,))
            target_row = cursor.fetchone()
            if target_row:
                target_lead = json.loads(target_row[0])
                target_cat = target_lead.get("category") or ""
                cursor.execute(
                    "SELECT lead_json FROM temp_leads WHERE place_id != ? ORDER BY id DESC LIMIT 10",
                    (place_id,)
                )
                rows = cursor.fetchall()
                for r in rows:
                    lead = json.loads(r[0])
                    if target_cat and lead.get("category") != target_cat and len(competitors) >= 1:
                        continue
                    seo_rep = lead.get("seo_report") or {}
                    issues = seo_rep.get("issues") or {}
                    has_schema = issues.get("schema_markup", {}).get("audit_status") == "Pass"
                    has_nap = issues.get("nap_consistency", {}).get("audit_status") == "Pass"
                    has_tracking = any("tracking" in k for k in issues.keys())

                    competitors.append(CompetitorComparison(
                        business_name=lead.get("name") or "Local Competitor",
                        place_id=lead.get("place_id"),
                        rating=lead.get("rating"),
                        reviews_count=lead.get("reviews_count"),
                        seo_score=seo_rep.get("seo_health_score"),
                        has_schema=has_schema,
                        has_nap=has_nap,
                        has_tracking=has_tracking,
                        trailing_gaps=[f"{lead.get('reviews_count', 0)} Google Reviews"]
                    ))
                    if len(competitors) >= 3:
                        break
    except Exception:
        pass

    return competitors


@router.post("/seo-audit/pagespeed", response_model=PageSpeedResult, summary="Run Google PageSpeed check")
def run_pagespeed_endpoint(payload: PageSpeedRequest) -> PageSpeedResult:
    """Runs on-demand Google PageSpeed Insights check with graceful fallback."""
    if not payload.url or not payload.url.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A valid website URL is required for PageSpeed check.",
        )
    _require_public_url(payload.url)
    try:
        from backend.seo_audit import pagespeed as ps_module
        if hasattr(ps_module, "check_pagespeed"):
            return ps_module.check_pagespeed(payload.url)
        elif hasattr(ps_module, "get_pagespeed_metrics"):
            return ps_module.get_pagespeed_metrics(payload.url)
    except Exception:
        pass

    return PageSpeedResult(
        mobile_score=None,
        desktop_score=None,
        status="Unavailable",
        details="Google PageSpeed Insights API key not configured or provider unavailable.",
    )


@router.post("/seo-audit/open-pagerank", summary="Run Open PageRank domain authority check")
@router.post("/seo-audit/pagerank", summary="Run Open PageRank domain authority check (alias)")
def run_open_pagerank_endpoint(payload: PageSpeedRequest) -> Dict[str, Any]:
    """Runs on-demand Open PageRank check with graceful fallback."""
    if not payload.url or not payload.url.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A valid website URL is required for Open PageRank check.",
        )
    _require_public_url(payload.url)
    from backend.seo_audit.open_pagerank import fetch_open_pagerank
    res = fetch_open_pagerank(payload.url)
    score_str = f"{res.page_rank_decimal}/10" if res.page_rank_decimal is not None else "N/A"
    return {
        **res.model_dump(),
        "score": score_str,
        "globalRank": res.rank or "N/A",
        "source": res.status,
    }


@router.get("/agency/branding", response_model=AgencyBranding, summary="Get Agency Branding profile")
def get_agency_branding_endpoint() -> AgencyBranding:
    """Returns the configured white-label agency branding profile."""
    return _get_saved_branding()


@router.post("/agency/branding", response_model=AgencyBranding, summary="Save Agency Branding profile")
def save_agency_branding_endpoint(
    branding: AgencyBranding,
    authorization: Optional[str] = Header(None),
) -> AgencyBranding:
    """Updates and saves the white-label agency branding profile. Admin only (Fix #4)."""
    security.require_admin_user(authorization)
    return _save_branding(branding)
