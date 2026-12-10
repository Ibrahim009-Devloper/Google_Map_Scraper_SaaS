"""
Main Orchestrator for On-Demand Local SEO Audits.
Handles per-business error isolation, concurrency, root-domain caching,
logging, and 21-column XLSX row formatting.
"""

import logging
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from typing import Any, List, Optional, Dict, Tuple
from urllib.parse import urlparse

from backend.seo_audit.models import AuditInput, SEOReport, AuditIssue
from backend.seo_audit.fetcher import fetch_page_for_audit, FetchResult, check_robots_and_sitemap
from backend.seo_audit.analyzer import run_all_seo_checks
from backend.seo_audit.crawler import crawl_site_for_audit
from backend.seo_audit.open_seo_checks import run_open_seo_checks, build_prioritized_work_queue
from backend.seo_audit.scorer import calculate_seo_health_and_pitch, calculate_seo_opportunity_score
from backend.seo_audit.icebreaker import generate_icebreaker_hook
from backend.seo_audit.config import SEO_XLSX_COLUMNS

logger = logging.getLogger("seo_audit")

_DEFAULT_FETCH_PAGE_FOR_AUDIT = fetch_page_for_audit
_DEEP_CRAWL_SEM = threading.Semaphore(3)
_MAX_DOMAIN_CACHE_ENTRIES = 500

# Thread-safe bounded LRU cache for root domain audits
_domain_audit_cache: "OrderedDict[Tuple[str, bool, bool, int], SEOReport]" = OrderedDict()
_cache_lock = threading.Lock()


def clear_domain_cache() -> None:
    """Clears the root domain audit cache (useful for testing or cache resets)."""
    with _cache_lock:
        _domain_audit_cache.clear()


def extract_root_domain(url: Optional[str]) -> str:
    """Extracts lowercase clean hostname/netloc without www for domain deduplication."""
    if not url:
        return ""
    clean = url.strip().lower()
    if not clean.startswith(("http://", "https://")):
        clean = "https://" + clean
    try:
        parsed = urlparse(clean)
        domain = parsed.netloc.replace("www.", "").strip()
        # Remove trailing port if any
        if ":" in domain:
            domain = domain.split(":")[0]
        return domain
    except Exception:
        return clean


def build_no_website_report(business: AuditInput) -> SEOReport:
    """Generates an agency-grade audit report for a business with no website."""
    hook = generate_icebreaker_hook(business, {}, has_website=False)
    pitch_priority = "Critical Pitch (No Website)"

    xlsx_row = {col: "No Website" for col in SEO_XLSX_COLUMNS}
    xlsx_row["Final URL & HTTP Status"] = "No Website"
    xlsx_row["SSL & HTTPS Redirect Status"] = "No Website"
    xlsx_row["Server Response (TTFB)"] = "No Website"
    xlsx_row["SEO Health Score"] = "N/A"
    xlsx_row["Lead Pitch Priority"] = pitch_priority
    xlsx_row["AI / Dynamic Icebreaker Hook"] = hook

    # Legacy keys for backward compatibility
    xlsx_row["Website Speed"] = "No Website"
    xlsx_row["Mobile Friendly"] = "No Website"
    xlsx_row["SEO Opportunity Score"] = "N/A"

    return SEOReport(
        url="",
        final_url="",
        http_status_summary="No Website",
        ssl_status="No Website",
        server_response_ttfb="No Website",
        ttfb_seconds=None,
        seo_health_score=None,
        opportunity_score=None,
        lead_pitch_priority=pitch_priority,
        extracted_title="",
        extracted_h1="",
        word_count=0,
        icebreaker_hook=hook,
        load_time_seconds=None,
        issues={},
        xlsx_row_data=xlsx_row,
        error_message="Business has no website URL provided.",
    )


def audit_single_business(
    business: AuditInput,
    cached_html: Optional[str] = None,
    cached_headers: Optional[Dict[str, str]] = None,
    elapsed_seconds: Optional[float] = None,
    use_cache: bool = True,
    run_pagespeed: Optional[bool] = None,
    run_open_pagerank: Optional[bool] = None,
    homepage_signals: Optional[Dict[str, Any]] = None,
    stop_event: Optional[Any] = None,
    max_pages: Optional[int] = None,
    crawl_budget_sec: Optional[float] = None,
    deep_crawl: bool = True,
) -> SEOReport:
    """
    Audits a single business website safely with full exception isolation.
    Uses bounded root-domain deduplication cache to ensure practitioner listings
    sharing a domain receive identical, non-conflicting metrics instantly.
    """
    url = (business.url or "").strip()
    if not url:
        return build_no_website_report(business)

    should_pagespeed = bool(business.run_pagespeed if run_pagespeed is None else run_pagespeed)
    should_open_pagerank = bool(business.run_open_pagerank if run_open_pagerank is None else run_open_pagerank)
    raw_max_pages = max_pages if max_pages is not None else getattr(business, "max_pages", 6)
    eff_pages = max(1, min(int(raw_max_pages or 6), 25))

    root_domain = extract_root_domain(url)
    cache_key = (root_domain, should_pagespeed, should_open_pagerank, eff_pages)

    # 1. Check Root Domain Cache
    if use_cache and root_domain and not should_pagespeed and not should_open_pagerank:
        with _cache_lock:
            cached_rep = _domain_audit_cache.get(cache_key)
            if cached_rep is not None:
                _domain_audit_cache.move_to_end(cache_key)
        if cached_rep:
            logger.info("Reusing cached SEO audit for domain '%s' (Business: %s)", root_domain, business.business_name or "Unknown")
            # Personalize the icebreaker hook for this specific business name/reviews
            custom_hook = generate_icebreaker_hook(
                business,
                cached_rep.issues,
                final_url=cached_rep.final_url,
                extracted_title=cached_rep.extracted_title,
                word_count=cached_rep.word_count,
                has_website=True,
                score=cached_rep.seo_health_score,
                is_js_rendered=cached_rep.is_js_rendered,
            )
            # Create a shallow copy with personalized hook
            new_row_data = dict(cached_rep.xlsx_row_data)
            new_row_data["AI / Dynamic Icebreaker Hook"] = custom_hook
            return cached_rep.model_copy(
                update={
                    "icebreaker_hook": custom_hook,
                    "xlsx_row_data": new_row_data,
                }
            )

    try:
        logger.info("Auditing SEO for business '%s' at %s", business.business_name or "Unknown", url)

        if cached_html is not None:
            if cached_html:
                has_robots, has_sitemap = check_robots_and_sitemap(url, timeout=2.0)
                fetch_res = FetchResult(
                    url=url,
                    final_url=url,
                    status_code=200,
                    initial_status_code=200,
                    elapsed_seconds=elapsed_seconds if elapsed_seconds is not None else 0.05,
                    html=cached_html,
                    headers=dict(cached_headers or {}),
                    has_robots=has_robots,
                    has_sitemap=has_sitemap,
                )
            else:
                fetch_res = FetchResult(
                    url=url,
                    final_url=url,
                    status_code=None,
                    initial_status_code=None,
                    elapsed_seconds=elapsed_seconds if elapsed_seconds is not None else 0.0,
                    html="",
                    headers=dict(cached_headers or {}),
                    error_message="Website unreachable or timed out.",
                )
        else:
            fetch_res = fetch_page_for_audit(url)

        check_res = run_all_seo_checks(business, fetch_res)
        issues = check_res["issues"]
        xlsx_row = check_res["xlsx_row"]
        extracted_title = check_res.get("extracted_title", "")
        extracted_h1 = check_res.get("extracted_h1", "")
        word_count = check_res.get("word_count", 0)
        is_https = check_res.get("is_https", False)
        is_js_rendered = bool(check_res.get("is_js_rendered", False))
        audited_page_type = check_res.get("audited_page_type", "homepage")

        # 1b. Open-SEO Multi-Page Crawl & Technical/Security/Weakness Checks
        pages_crawled = 0
        deep_crawl_completed = False
        broken_links_count = 0
        redirect_chains_count = 0
        duplicate_titles_count = 0
        duplicate_metas_count = 0
        mixed_content_count = 0
        security_headers_score: Optional[int] = None
        work_queue: List[Dict[str, Any]] = []

        is_http_error = fetch_res.status_code is not None and fetch_res.status_code >= 400
        if fetch_res.html and not is_http_error:
            allow_live_crawl = bool(
                deep_crawl
                and eff_pages > 1
                and fetch_page_for_audit is _DEFAULT_FETCH_PAGE_FOR_AUDIT
            )
            try:
                if allow_live_crawl:
                    budget = float(
                        crawl_budget_sec
                        if crawl_budget_sec is not None
                        else (15.0 if eff_pages >= 15 else 6.0)
                    )
                    with _DEEP_CRAWL_SEM:
                        crawl_res = crawl_site_for_audit(
                            fetch_res.final_url or url,
                            max_pages=eff_pages,
                            total_budget_sec=budget,
                            cached_home_html=fetch_res.html,
                            cached_home_headers=fetch_res.headers or {},
                            stop_event=stop_event,
                        )
                else:
                    crawl_res = crawl_site_for_audit(
                        fetch_res.final_url or url,
                        max_pages=1,
                        total_budget_sec=2.0,
                        cached_home_html=fetch_res.html,
                        cached_home_headers=fetch_res.headers or {},
                        stop_event=stop_event,
                    )
                open_issues, open_summary = run_open_seo_checks(
                    crawl_res,
                    homepage_signals=homepage_signals,
                    is_js_rendered_hint=is_js_rendered,
                )
                for k, v in open_issues.items():
                    if k not in issues:
                        issues[k] = v
                is_js_rendered = bool(is_js_rendered or open_summary.get("is_js_rendered", False))
                pages_crawled = int(open_summary.get("pages_crawled", len(crawl_res.pages)))
                deep_crawl_completed = bool(eff_pages >= 15 and pages_crawled >= 1)
                broken_links_count = int(open_summary.get("broken_links_count", 0))
                redirect_chains_count = int(open_summary.get("redirect_chains_count", 0))
                duplicate_titles_count = int(open_summary.get("duplicate_titles_count", 0))
                duplicate_metas_count = int(open_summary.get("duplicate_metas_count", 0))
                mixed_content_count = int(open_summary.get("mixed_content_count", 0))
                security_headers_score = open_summary.get("security_headers_score")
                work_queue = build_prioritized_work_queue(issues, crawl_res)
            except Exception as crawl_exc:
                logger.warning("Open-SEO crawl/check failed for %s: %s", url, crawl_exc)
                work_queue = build_prioritized_work_queue(issues, None)
        else:
            work_queue = build_prioritized_work_queue(issues, None)

        # 2. Compute Health Score & Pitch Priority
        health_score, pitch_priority = calculate_seo_health_and_pitch(
            issues=issues,
            has_website=True,
            is_https=is_https,
            business_rating=business.rating,
            reviews_count=business.reviews_count,
            is_js_rendered=is_js_rendered,
        )

        # 3. Generate Personalized Icebreaker Hook
        icebreaker = generate_icebreaker_hook(
            business=business,
            issues=issues,
            final_url=fetch_res.final_url or url,
            extracted_title=extracted_title,
            word_count=word_count,
            has_website=True,
            score=health_score,
            is_js_rendered=is_js_rendered,
        )

        # 4. Fill in the Scoring & Outreach Columns (Strict N/A Policy)
        if is_js_rendered:
            xlsx_row["SEO Health Score"] = "N/A (JS-Rendered)"
            xlsx_row["SEO Opportunity Score"] = "N/A (JS-Rendered)"
            opp_score = None
        elif health_score is not None:
            xlsx_row["SEO Health Score"] = health_score
            opp_score = 100 - health_score
            xlsx_row["SEO Opportunity Score"] = opp_score
        else:
            xlsx_row["SEO Health Score"] = "N/A"
            xlsx_row["SEO Opportunity Score"] = "N/A"
            opp_score = None

        xlsx_row["Lead Pitch Priority"] = pitch_priority
        xlsx_row["AI / Dynamic Icebreaker Hook"] = icebreaker

        # Populate legacy keys for backward compatibility
        xlsx_row["Website Speed"] = xlsx_row.get("Server Response (TTFB)", "Unverified")
        xlsx_row["Mobile Friendly"] = xlsx_row.get("Mobile Friendly", "Pass: Viewport Meta Tag Present")

        final_url_str = fetch_res.final_url or url
        http_summary = xlsx_row.get("Final URL & HTTP Status", "")
        ssl_summary = xlsx_row.get("SSL & HTTPS Redirect Status", "")
        ttfb_summary = xlsx_row.get("Server Response (TTFB)", "")

        pagespeed_dict = None
        if should_pagespeed:
            try:
                from backend.seo_audit import pagespeed as ps_module
                ps_res = ps_module.check_pagespeed(final_url_str) if hasattr(ps_module, "check_pagespeed") else ps_module.get_pagespeed_metrics(final_url_str)
                pagespeed_dict = ps_res.model_dump() if hasattr(ps_res, "model_dump") else dict(ps_res)
                mob_score = pagespeed_dict.get("mobile_score")
                xlsx_row["PageSpeed Mobile Score"] = mob_score if mob_score is not None else pagespeed_dict.get("status", "Unavailable")
            except Exception as ps_exc:
                pagespeed_dict = {"status": "Unavailable", "details": str(ps_exc)}

        opr_dict = None
        if should_open_pagerank:
            try:
                from backend.seo_audit.open_pagerank import fetch_open_pagerank
                opr_res = fetch_open_pagerank(final_url_str)
                opr_dict = opr_res.model_dump()
                xlsx_row["Domain PageRank"] = opr_res.page_rank_decimal if opr_res.page_rank_decimal is not None else opr_res.status
            except Exception as opr_exc:
                opr_dict = {"status": "Unavailable", "details": str(opr_exc)}

        report = SEOReport(
            url=url,
            final_url=final_url_str,
            http_status_summary=http_summary,
            ssl_status=ssl_summary,
            server_response_ttfb=ttfb_summary,
            ttfb_seconds=fetch_res.elapsed_seconds,
            seo_health_score=health_score,
            opportunity_score=opp_score,
            lead_pitch_priority=pitch_priority,
            extracted_title=extracted_title,
            extracted_h1=extracted_h1,
            word_count=word_count,
            icebreaker_hook=icebreaker,
            load_time_seconds=fetch_res.elapsed_seconds,
            is_js_rendered=is_js_rendered,
            audited_page_type=audited_page_type,
            issues=issues,
            xlsx_row_data=xlsx_row,
            pagespeed_data=pagespeed_dict,
            open_pagerank_data=opr_dict,
            pages_crawled=pages_crawled,
            deep_crawl_completed=deep_crawl_completed,
            broken_links_count=broken_links_count,
            redirect_chains_count=redirect_chains_count,
            duplicate_titles_count=duplicate_titles_count,
            duplicate_metas_count=duplicate_metas_count,
            mixed_content_count=mixed_content_count,
            security_headers_score=security_headers_score,
            work_queue=work_queue,
            error_message=fetch_res.error_message,
        )

        # Store in bounded root domain cache
        if use_cache and root_domain:
            with _cache_lock:
                _domain_audit_cache[cache_key] = report
                _domain_audit_cache.move_to_end(cache_key)
                while len(_domain_audit_cache) > _MAX_DOMAIN_CACHE_ENTRIES:
                    _domain_audit_cache.popitem(last=False)

        return report

    except Exception as exc:
        logger.exception("Unexpected error auditing %s: %s", url, exc)
        err_row = {col: "Not Tested" for col in SEO_XLSX_COLUMNS}
        err_row["SEO Health Score"] = "Not Tested"
        err_row["Lead Pitch Priority"] = "Not Tested"
        err_row["AI / Dynamic Icebreaker Hook"] = f"Could not audit website for {business.business_name or 'lead'}."
        # Legacy
        err_row["Website Speed"] = "Not Tested"
        err_row["Mobile Friendly"] = "Not Tested"
        err_row["SEO Opportunity Score"] = "Not Tested"

        return SEOReport(
            url=url,
            final_url=url,
            http_status_summary="Error",
            ssl_status="Error",
            server_response_ttfb="Error",
            ttfb_seconds=None,
            seo_health_score=None,
            opportunity_score=None,
            lead_pitch_priority="Critical Pitch",
            extracted_title="",
            extracted_h1="",
            word_count=0,
            icebreaker_hook=err_row["AI / Dynamic Icebreaker Hook"],
            load_time_seconds=None,
            issues={},
            xlsx_row_data=err_row,
            error_message=str(exc),
        )


def infer_default_city_from_inputs(businesses: List[AuditInput]) -> Optional[str]:
    """Infers default search city by taking the most frequent city (mode) from non-empty addresses."""
    from collections import Counter
    city_counts = Counter()
    for b in businesses:
        actual = b.get_actual_city()
        if actual:
            city_counts[actual] += 1
        elif b.target_city and b.target_city.strip() and b.target_city.lower() not in ("downtown", "midtown", "uptown"):
            city_counts[b.target_city.strip()] += 1
        elif b.city and b.city.strip() and b.city.lower() not in ("downtown", "midtown", "uptown"):
            city_counts[b.city.strip()] += 1

    if city_counts:
        return city_counts.most_common(1)[0][0]
    return None


def audit_bulk_businesses(
    businesses: List[AuditInput],
    max_workers: int = 10,
) -> List[SEOReport]:
    """
    Audits multiple businesses concurrently with thread pooling while
    preserving the exact input order.
    Automatically infers default_search_city (mode) for Service Area Businesses where Full Address is empty.
    """
    if not businesses:
        return []

    default_city = infer_default_city_from_inputs(businesses)
    if default_city:
        for b in businesses:
            if not b.get_actual_city() and (not b.target_city or not b.target_city.strip()):
                b.target_city = default_city
            if not b.city or not b.city.strip():
                b.city = default_city

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        reports = list(executor.map(audit_single_business, businesses))

    return reports


# Backward-compatible alias
bulk_audit_businesses = audit_bulk_businesses
