"""
DataForSEO-Free Open-SEO Multi-Page & Technical Audit Checks + Work Queue Builder.
Evaluates crawled pages for:
- Broken internal links (4xx/5xx) & server errors (5xx)
- Redirect chains (>= 2 hops) & redirect loops
- Duplicate <title>, duplicate <meta description>, near-duplicate content
- Conflicting / broken canonicals & robots.txt blocked pages
- Mixed content (HTTP resources on HTTPS), Security headers (HSTS/CSP/XFO/XCTO)
- HTML lang & charset, Favicon, Images missing width/height (CLS), Thin content (< 300 words)
- Unified Website Weaknesses (missing contact/quote form, live chat, analytics pixel)
- JS-Rendered SPA Guard (prevents false-positive Thin Content / Missing H1 / No Form errors)
"""

from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin

from backend.seo_audit.crawler import CrawledPage, SiteCrawlResult
from backend.seo_audit.models import AuditIssue

_SECURITY_HEADERS = (
    "strict-transport-security",
    "content-security-policy",
    "x-frame-options",
    "x-content-type-options",
)


_LEGACY_ALIAS_KEYS = frozenset({"website_speed", "canonical_robots", "contact_maps_embed"})


def run_open_seo_checks(
    crawl: SiteCrawlResult,
    homepage_signals: Optional[Dict[str, Any]] = None,
    is_js_rendered_hint: bool = False,
) -> Tuple[Dict[str, AuditIssue], Dict[str, Any]]:
    """
    Runs all Open-SEO multi-page, technical, security, and unified website-weakness checks.
    Returns `(issues_dict, summary_stats_dict)`.
    """
    issues: Dict[str, AuditIssue] = {}
    pages = crawl.pages or []
    home = pages[0] if pages else None
    is_spa = bool((home and home.is_js_rendered) or is_js_rendered_hint)

    stats: Dict[str, Any] = {
        "pages_crawled": len(pages),
        "broken_links_count": 0,
        "redirect_chains_count": 0,
        "duplicate_titles_count": 0,
        "duplicate_metas_count": 0,
        "mixed_content_count": 0,
        "security_headers_score": 0,
        "is_js_rendered": is_spa,
    }

    if not pages:
        return issues, stats

    # 0. JS-Rendered SPA Guard
    if is_spa:
        issues["js_rendered_spa"] = AuditIssue(
            check_name="JS-Rendered / Partial Audit",
            audit_status="Unverified",
            priority="Low",
            severity="Low",
            confidence="Unverified",
            evidence_url=home.url if home else crawl.root_url,
            evidence="JS-Rendered / Partial Audit: Homepage appears to be a client-side JavaScript SPA (<30 static words). Content & form checks are marked Unverified to avoid false positives.",
            recommended_fix="Enable Server-Side Rendering (SSR) or static pre-rendering so Googlebot and crawlers see full HTML content immediately.",
            xlsx_summary="JS-Rendered / Partial Audit",
        )

    # 1. Broken Internal Links (4xx/5xx) & Server Errors (5xx)
    broken_4xx = [b for b in crawl.broken_links if 400 <= int(b.get("status_code", 0)) < 500]
    broken_5xx = [b for b in crawl.broken_links if int(b.get("status_code", 0)) >= 500]
    stats["broken_links_count"] = len(crawl.broken_links)
    if crawl.broken_links:
        urls = [b["url"] for b in crawl.broken_links[:10]]
        issues["broken_internal_links"] = AuditIssue(
            check_name="Broken Internal Links (4xx/5xx)",
            audit_status="Fail",
            priority="Critical",
            severity="Critical",
            evidence_url=urls[0],
            evidence=f"Found {len(crawl.broken_links)} broken internal link(s) ({len(broken_4xx)} 4xx, {len(broken_5xx)} 5xx): {', '.join(urls[:3])}",
            recommended_fix="Update or remove broken internal links, or configure 301 redirects to live destination pages.",
            xlsx_summary=f"Fail ({len(crawl.broken_links)} broken)",
        )
    else:
        issues["broken_internal_links"] = AuditIssue(
            check_name="Broken Internal Links (4xx/5xx)",
            audit_status="Pass",
            priority="None",
            severity="None",
            evidence=f"0 broken internal links across {len(pages)} crawled page(s).",
            xlsx_summary="Pass",
        )

    # 2. Redirect Chains (>= 2 hops) & Loops
    chain_pages = [p for p in pages if p.redirect_hops >= 2 or p.is_redirect_loop]
    stats["redirect_chains_count"] = len(chain_pages)
    if chain_pages:
        urls = [p.url for p in chain_pages[:10]]
        issues["redirect_chains"] = AuditIssue(
            check_name="Redirect Chains & Loops",
            audit_status="Warning",
            priority="Medium",
            severity="Medium",
            evidence_url=urls[0],
            evidence=f"{len(chain_pages)} URL(s) have multi-hop redirect chains or loops: {', '.join(urls[:3])}",
            recommended_fix="Point internal links directly to final canonical URLs and collapse multi-hop 301/302 chains into a single hop.",
            xlsx_summary=f"Warning ({len(chain_pages)} chains)",
        )
    else:
        issues["redirect_chains"] = AuditIssue(
            check_name="Redirect Chains & Loops",
            audit_status="Pass",
            priority="None",
            severity="None",
            evidence="No multi-hop redirect chains or loops detected.",
            xlsx_summary="Pass",
        )

    # 3. Duplicate Titles & Duplicate Meta Descriptions across crawled pages
    ok_pages = [p for p in pages if p.status_code == 200]
    title_map: Dict[str, List[str]] = defaultdict(list)
    meta_map: Dict[str, List[str]] = defaultdict(list)
    hash_map: Dict[str, List[str]] = defaultdict(list)
    for p in ok_pages:
        if p.title:
            title_map[p.title.strip().lower()].append(p.url)
        if p.meta_description:
            meta_map[p.meta_description.strip().lower()].append(p.url)
        if p.content_hash:
            hash_map[p.content_hash].append(p.url)

    dup_title_urls = [u for urls in title_map.values() if len(urls) > 1 for u in urls]
    dup_meta_urls = [u for urls in meta_map.values() if len(urls) > 1 for u in urls]
    dup_content_urls = [u for urls in hash_map.values() if len(urls) > 1 for u in urls]
    stats["duplicate_titles_count"] = len(dup_title_urls)
    stats["duplicate_metas_count"] = len(dup_meta_urls)

    if dup_title_urls:
        issues["duplicate_titles"] = AuditIssue(
            check_name="Duplicate Title Tags",
            audit_status="Warning",
            priority="High",
            severity="High",
            evidence_url=dup_title_urls[0],
            evidence=f"{len(dup_title_urls)} crawled pages share identical <title> tags: {', '.join(dup_title_urls[:3])}",
            recommended_fix="Write a unique, keyword-targeted <title> tag for every indexable page to prevent cannibalization.",
            xlsx_summary=f"Warning ({len(dup_title_urls)} dupes)",
        )
    else:
        issues["duplicate_titles"] = AuditIssue(
            check_name="Duplicate Title Tags",
            audit_status="Pass",
            priority="None",
            severity="None",
            evidence="All crawled pages have unique <title> tags.",
            xlsx_summary="Pass",
        )

    if dup_meta_urls:
        issues["duplicate_meta_descriptions"] = AuditIssue(
            check_name="Duplicate Meta Descriptions",
            audit_status="Warning",
            priority="Medium",
            severity="Medium",
            evidence_url=dup_meta_urls[0],
            evidence=f"{len(dup_meta_urls)} crawled pages share identical meta descriptions: {', '.join(dup_meta_urls[:3])}",
            recommended_fix="Author unique 140-160 character meta descriptions summarizing each page's specific service or offer.",
            xlsx_summary=f"Warning ({len(dup_meta_urls)} dupes)",
        )
    else:
        issues["duplicate_meta_descriptions"] = AuditIssue(
            check_name="Duplicate Meta Descriptions",
            audit_status="Pass",
            priority="None",
            severity="None",
            evidence="No duplicate meta descriptions across crawled pages.",
            xlsx_summary="Pass",
        )

    if dup_content_urls and not is_spa:
        issues["duplicate_content"] = AuditIssue(
            check_name="Duplicate Page Content",
            audit_status="Warning",
            priority="Medium",
            severity="Medium",
            evidence_url=dup_content_urls[0],
            evidence=f"{len(dup_content_urls)} pages have identical body content fingerprints: {', '.join(dup_content_urls[:3])}",
            recommended_fix="Consolidate duplicate pages via 301 redirects or add self-referencing canonical tags and unique copy.",
            xlsx_summary=f"Warning ({len(dup_content_urls)} pages)",
        )

    # 4. Conflicting / Broken Canonicals & robots.txt Blocked Pages
    broken_set = {b["url"].rstrip("/") for b in crawl.broken_links}
    bad_canon_urls: List[str] = []
    for p in ok_pages:
        if p.canonical:
            resolved_c = urljoin(p.final_url or p.url, p.canonical).rstrip("/")
            if resolved_c in broken_set:
                bad_canon_urls.append(p.url)
    if bad_canon_urls:
        issues["conflicting_canonicals"] = AuditIssue(
            check_name="Conflicting / Broken Canonicals",
            audit_status="Fail",
            priority="Critical",
            severity="Critical",
            evidence_url=bad_canon_urls[0],
            evidence=f"{len(bad_canon_urls)} page(s) point rel=canonical to a 4xx/5xx URL: {', '.join(bad_canon_urls[:3])}",
            recommended_fix="Update canonical link tags so they point only to live HTTP 200 indexable URLs.",
            xlsx_summary=f"Fail ({len(bad_canon_urls)} broken)",
        )

    if crawl.robots_blocked_urls:
        issues["robots_blocked_pages"] = AuditIssue(
            check_name="Pages Blocked by robots.txt",
            audit_status="Warning",
            priority="High",
            severity="High",
            evidence_url=crawl.robots_blocked_urls[0],
            evidence=f"{len(crawl.robots_blocked_urls)} internal URL(s) are disallowed by robots.txt: {', '.join(crawl.robots_blocked_urls[:3])}",
            recommended_fix="Review robots.txt Disallow rules to confirm important service/product pages are not accidentally blocked.",
            xlsx_summary=f"Warning ({len(crawl.robots_blocked_urls)} blocked)",
        )

    # 5. Mixed Content (HTTP assets on HTTPS pages)
    mixed_pages = [p for p in ok_pages if p.mixed_content_urls]
    total_mixed = sum(len(p.mixed_content_urls) for p in mixed_pages)
    stats["mixed_content_count"] = total_mixed
    if total_mixed > 0:
        issues["mixed_content"] = AuditIssue(
            check_name="Mixed Content (HTTP on HTTPS)",
            audit_status="Fail",
            priority="High",
            severity="High",
            evidence_url=mixed_pages[0].url,
            evidence=f"Found {total_mixed} insecure http:// asset(s) loaded on HTTPS page(s), e.g. {mixed_pages[0].mixed_content_urls[0]}",
            recommended_fix="Update all embedded image, script, CSS, and iframe URLs to https:// so browsers don't block resources.",
            xlsx_summary=f"Fail ({total_mixed} assets)",
        )
    else:
        issues["mixed_content"] = AuditIssue(
            check_name="Mixed Content (HTTP on HTTPS)",
            audit_status="Pass",
            priority="None",
            severity="None",
            evidence="No insecure HTTP mixed-content resources detected.",
            xlsx_summary="Pass",
        )

    # 6. Security Headers (HSTS, CSP, X-Frame-Options, X-Content-Type-Options)
    hdrs = home.headers if home else {}
    present_sec = [h for h in _SECURITY_HEADERS if hdrs.get(h)]
    missing_sec = [h for h in _SECURITY_HEADERS if not hdrs.get(h)]
    sec_score = int(round((len(present_sec) / len(_SECURITY_HEADERS)) * 100))
    stats["security_headers_score"] = sec_score
    if missing_sec:
        issues["security_headers"] = AuditIssue(
            check_name="HTTP Security Headers",
            audit_status="Warning" if len(present_sec) >= 2 else "Fail",
            priority="Medium" if len(present_sec) >= 2 else "High",
            severity="Medium" if len(present_sec) >= 2 else "High",
            evidence_url=home.url if home else crawl.root_url,
            evidence=f"Security headers score {sec_score}/100. Missing: {', '.join(missing_sec)}",
            recommended_fix="Configure HSTS, Content-Security-Policy, X-Frame-Options, and X-Content-Type-Options at Nginx/CDN.",
            xlsx_summary=f"{sec_score}/100 (missing {len(missing_sec)})",
        )
    else:
        issues["security_headers"] = AuditIssue(
            check_name="HTTP Security Headers",
            audit_status="Pass",
            priority="None",
            severity="None",
            evidence="All 4 core HTTP security headers (HSTS, CSP, XFO, XCTO) present.",
            xlsx_summary="100/100 Pass",
        )

    # 7. HTML lang, charset & Favicon
    missing_basics: List[str] = []
    if home and not home.lang:
        missing_basics.append("html[lang]")
    if home and not home.charset:
        missing_basics.append("meta[charset]")
    if home and not home.has_favicon:
        missing_basics.append("favicon")
    if missing_basics:
        issues["html_lang_charset"] = AuditIssue(
            check_name="HTML Lang, Charset & Favicon",
            audit_status="Warning",
            priority="Low",
            severity="Low",
            evidence_url=home.url if home else crawl.root_url,
            evidence=f"Missing baseline document tags on homepage: {', '.join(missing_basics)}",
            recommended_fix='Add <html lang="en">, <meta charset="utf-8">, and a <link rel="icon"> tag in <head>.',
            xlsx_summary=f"Warning (missing {', '.join(missing_basics)})",
        )
    else:
        issues["html_lang_charset"] = AuditIssue(
            check_name="HTML Lang, Charset & Favicon",
            audit_status="Pass",
            priority="None",
            severity="None",
            evidence="Homepage declares html[lang], meta[charset], and favicon.",
            xlsx_summary="Pass",
        )

    # 8. Images Missing width/height (CLS risk)
    imgs_missing_total = sum(p.images_missing_dims for p in ok_pages)
    if imgs_missing_total >= 3:
        affected_img_urls = [p.url for p in ok_pages if p.images_missing_dims > 0][:10]
        issues["images_missing_dimensions"] = AuditIssue(
            check_name="Images Missing Width/Height (CLS)",
            audit_status="Warning",
            priority="Low",
            severity="Low",
            evidence_url=affected_img_urls[0] if affected_img_urls else crawl.root_url,
            evidence=f"{imgs_missing_total} image(s) lack explicit width/height attributes across {len(affected_img_urls)} page(s), causing layout shift (CLS).",
            recommended_fix="Add explicit width and height attributes to <img> tags to stabilize Cumulative Layout Shift (CLS).",
            xlsx_summary=f"Warning ({imgs_missing_total} imgs)",
        )

    # 9. Thin Content Pages (< 300 words) — guarded for JS-Rendered SPAs!
    if is_spa:
        issues["thin_content_pages"] = AuditIssue(
            check_name="Thin Content Pages (<300 words)",
            audit_status="Unverified",
            priority="Low",
            severity="Low",
            confidence="Unverified",
            evidence_url=home.url if home else crawl.root_url,
            evidence="JS-Rendered / Partial Audit: Skipped thin-content check because site renders content via client-side JavaScript.",
            recommended_fix="Verify rendered word count with SSR or pre-rendering.",
            xlsx_summary="Unverified (JS SPA)",
        )
    else:
        thin_pages = [p for p in ok_pages if not p.is_js_rendered and p.word_count < 300]
        if thin_pages:
            thin_urls = [p.url for p in thin_pages[:10]]
            issues["thin_content_pages"] = AuditIssue(
                check_name="Thin Content Pages (<300 words)",
                audit_status="Warning",
                priority="Medium",
                severity="Medium",
                evidence_url=thin_urls[0],
                evidence=f"{len(thin_pages)} of {len(ok_pages)} crawled page(s) have fewer than 300 words: {', '.join(thin_urls[:3])}",
                recommended_fix="Expand key landing/service pages to 500+ words with local relevance, FAQs, and clear service details.",
                xlsx_summary=f"Warning ({len(thin_pages)} thin)",
            )
        else:
            issues["thin_content_pages"] = AuditIssue(
                check_name="Thin Content Pages (<300 words)",
                audit_status="Pass",
                priority="None",
                severity="None",
                evidence=f"All {len(ok_pages)} crawled page(s) have 300+ words.",
                xlsx_summary="Pass",
            )

    # 10. Unified Website Conversion & Tracking Weaknesses (from Layer-1 signals, guarded for SPAs!)
    if homepage_signals and not is_spa:
        if homepage_signals.get("has_contact_form") is False and homepage_signals.get("has_quote_form") is False:
            issues["website_missing_contact_form"] = AuditIssue(
                check_name="Missing Lead / Contact Form",
                audit_status="Warning",
                priority="Medium",
                severity="Medium",
                evidence_url=home.url if home else crawl.root_url,
                evidence="No contact or quote-request <form> detected on the homepage.",
                recommended_fix="Add a visible above-the-fold contact or quote request form to capture leads 24/7.",
                xlsx_summary="Missing Contact Form",
            )
        if homepage_signals.get("has_ga4") is False and homepage_signals.get("has_gtm") is False and homepage_signals.get("has_meta_pixel") is False:
            issues["website_missing_analytics"] = AuditIssue(
                check_name="Missing Analytics / Conversion Tracking",
                audit_status="Warning",
                priority="Low",
                severity="Low",
                evidence_url=home.url if home else crawl.root_url,
                evidence="No GA4, Google Tag Manager, or Meta Pixel detected on the website.",
                recommended_fix="Install GA4 (via GTM) and Meta Pixel to track form submissions, calls, and ad ROI.",
                xlsx_summary="No Analytics/Pixel",
            )

    return issues, stats


def _map_issue_to_queue_severity(issue: AuditIssue) -> str:
    pri = (issue.priority or issue.severity or "None").lower()
    st = (issue.audit_status or "").lower()
    if pri == "critical" or (st == "fail" and pri in ("critical", "high")):
        return "Critical"
    if st in ("fail", "warning") or pri in ("high", "medium"):
        return "Warning"
    return "Info"


def build_prioritized_work_queue(
    issues: Dict[str, AuditIssue],
    crawl: Optional[SiteCrawlResult] = None,
) -> List[Dict[str, Any]]:
    """
    Converts all non-Pass AuditIssues into a strictly ordered Work Queue:
    Critical -> Warning -> Info, attaching affected_urls & how_to_fix.
    """
    sev_rank = {"Critical": 0, "Warning": 1, "Info": 2}
    queue: List[Dict[str, Any]] = []

    broken_urls = [b["url"] for b in (crawl.broken_links if crawl else [])][:10]

    for key, issue in (issues or {}).items():
        if key in _LEGACY_ALIAS_KEYS or issue.audit_status == "Pass":
            continue
        severity = _map_issue_to_queue_severity(issue)
        affected: List[str] = []
        if key == "broken_internal_links" and broken_urls:
            affected = broken_urls
        elif key == "robots_blocked_pages" and crawl and crawl.robots_blocked_urls:
            affected = crawl.robots_blocked_urls[:10]
        elif issue.evidence_url:
            affected = [issue.evidence_url]

        queue.append(
            {
                "check_key": key,
                "title": issue.check_name,
                "severity": severity,
                "status": issue.audit_status,
                "affected_count": max(1, len(affected)),
                "affected_urls": affected,
                "evidence": issue.evidence,
                "how_to_fix": issue.recommended_fix or "Review and resolve this technical/on-page issue.",
            }
        )

    queue.sort(key=lambda item: (sev_rank.get(item["severity"], 2), item["title"]))
    return queue
