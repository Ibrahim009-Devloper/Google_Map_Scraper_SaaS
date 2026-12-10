"""
High-Speed Open-SEO Multi-Page Site Crawler (curl_cffi + selectolax).
Supports tiered depth:
- Bulk scrapes: max_pages=6, total_budget_sec=6.0
- On-demand Full SEO Report: max_pages=20, total_budget_sec=15.0

Safety guarantees:
- SSRF guard via is_safe_public_url on every seed, sitemap URL, and redirect hop.
- Rejects binary assets (.pdf, images, archives, etc.) and caps response bodies at 2 MB.
- Discards raw HTML immediately after selectolax extraction to keep memory < 25 MB.
- Respects stop_event for fast cancellation.
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
import hashlib
import re
import time
from typing import Any, Callable, Dict, List, Optional, Set
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

try:
    from selectolax.lexbor import LexborHTMLParser as HTMLParser
except ImportError:
    from selectolax.parser import HTMLParser

from curl_cffi import requests as cffi_requests

from config import DEFAULT_IMPERSONATE
from agent.web_enricher import extract_domain, is_safe_public_url
from proxy_manager import get_proxy_manager

_MAX_BODY_BYTES = 2 * 1024 * 1024  # 2 MB cap per page
_BINARY_EXT_RE = re.compile(
    r"\.(?:pdf|jpe?g|png|gif|svg|webp|ico|zip|rar|tar|gz|mp4|mp3|avi|mov|doc|docx|xls|xlsx|ppt|pptx|css|js|xml|json|woff2?|ttf|eot)$",
    re.I,
)
_SPA_MOUNT_IDS = ("root", "app", "__next", "___gatsby", "main-content", "app-root")


@dataclass
class CrawledPage:
    url: str
    final_url: str
    status_code: int = 200
    redirect_hops: int = 0
    redirect_chain: List[str] = field(default_factory=list)
    is_redirect_loop: bool = False
    ttfb_seconds: float = 0.0
    headers: Dict[str, str] = field(default_factory=dict)
    title: str = ""
    meta_description: str = ""
    h1: str = ""
    canonical: str = ""
    meta_robots: str = ""
    word_count: int = 0
    lang: str = ""
    charset: str = ""
    has_favicon: bool = False
    mixed_content_urls: List[str] = field(default_factory=list)
    images_missing_dims: int = 0
    images_total: int = 0
    internal_links: List[str] = field(default_factory=list)
    content_hash: str = ""
    is_js_rendered: bool = False


@dataclass
class SiteCrawlResult:
    root_url: str
    root_domain: str
    pages: List[CrawledPage] = field(default_factory=list)
    broken_links: List[Dict[str, Any]] = field(default_factory=list)
    robots_blocked_urls: List[str] = field(default_factory=list)
    sitemap_urls_found: int = 0
    elapsed_seconds: float = 0.0


def _normalize_headers(raw_headers: Any) -> Dict[str, str]:
    if not raw_headers:
        return {}
    out: Dict[str, str] = {}
    try:
        for k, v in raw_headers.items():
            out[str(k).lower()] = str(v)
    except Exception:
        pass
    return out


def _canonical_url(url: str) -> str:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = parsed.path.rstrip("/") or "/"
    return f"{parsed.scheme.lower()}://{host}{path}"


def _is_dns_safe_public_url(url: str) -> bool:
    if not is_safe_public_url(url):
        return False
    try:
        from backend.seo_audit.fetcher import validate_public_http_url
        validate_public_http_url(url)
        return True
    except Exception:
        return False


def _default_page_fetcher(url: str, timeout: float = 3.0) -> Dict[str, Any]:
    """Fetches a URL tracking redirect hops, status code, headers, and HTML (<= 2 MB)."""
    if not _is_dns_safe_public_url(url):
        return {"url": url, "final_url": url, "status_code": 0, "redirect_hops": 0, "redirect_chain": [], "headers": {}, "html": ""}

    current_url = url
    chain: List[str] = [current_url]
    seen_urls: Set[str] = {current_url}
    hops = 0
    is_loop = False
    t0 = time.perf_counter()

    proxy_manager = get_proxy_manager()
    _, proxy_kwargs = proxy_manager.request_kwargs()

    resp = None
    try:
        while hops <= 5:
            if not _is_dns_safe_public_url(current_url):
                return {"url": url, "final_url": current_url, "status_code": 0, "redirect_hops": hops, "redirect_chain": chain, "headers": {}, "html": ""}
            resp = cffi_requests.get(
                current_url,
                impersonate=DEFAULT_IMPERSONATE,
                timeout=timeout,
                allow_redirects=False,
                **proxy_kwargs,
            )
            status = int(getattr(resp, "status_code", 0) or 0)
            if 300 <= status < 400:
                loc = resp.headers.get("location") if getattr(resp, "headers", None) else None
                if not loc:
                    break
                nxt = urljoin(current_url, loc).split("#", 1)[0]
                if nxt in seen_urls:
                    is_loop = True
                    chain.append(nxt)
                    break
                seen_urls.add(nxt)
                chain.append(nxt)
                current_url = nxt
                hops += 1
                continue
            break
    except Exception:
        return {
            "url": url,
            "final_url": current_url,
            "status_code": 0,
            "redirect_hops": hops,
            "redirect_chain": chain,
            "is_redirect_loop": is_loop,
            "ttfb_seconds": round(time.perf_counter() - t0, 2),
            "headers": {},
            "html": "",
        }

    elapsed = round(time.perf_counter() - t0, 2)
    status = int(getattr(resp, "status_code", 0) or 0) if resp is not None else 0
    headers = _normalize_headers(getattr(resp, "headers", None)) if resp is not None else {}
    ctype = headers.get("content-type", "").lower()
    html_text = ""
    if resp is not None and status == 200 and (not ctype or "html" in ctype or "xml" in ctype or "text" in ctype):
        raw_content = getattr(resp, "content", b"") or b""
        if len(raw_content) <= _MAX_BODY_BYTES:
            html_text = raw_content.decode("utf-8", errors="replace")
        else:
            html_text = raw_content[:_MAX_BODY_BYTES].decode("utf-8", errors="replace")

    return {
        "url": url,
        "final_url": current_url,
        "status_code": status,
        "redirect_hops": hops,
        "redirect_chain": chain if hops > 0 else [],
        "is_redirect_loop": is_loop,
        "ttfb_seconds": elapsed,
        "headers": headers,
        "html": html_text,
    }


def _parse_crawled_page(
    url: str,
    final_url: str,
    status_code: int,
    html: str,
    headers: Dict[str, str],
    root_domain: str,
    redirect_hops: int = 0,
    redirect_chain: Optional[List[str]] = None,
    is_redirect_loop: bool = False,
    ttfb_seconds: float = 0.0,
) -> CrawledPage:
    page = CrawledPage(
        url=url,
        final_url=final_url or url,
        status_code=status_code,
        redirect_hops=redirect_hops,
        redirect_chain=list(redirect_chain or []),
        is_redirect_loop=is_redirect_loop,
        ttfb_seconds=ttfb_seconds,
        headers={k.lower(): str(v) for k, v in (headers or {}).items()},
    )
    if not html or status_code >= 400:
        return page

    tree = HTMLParser(html)
    html_node = tree.css_first("html")
    if html_node:
        page.lang = (html_node.attributes.get("lang") or "").strip()

    charset_meta = tree.css_first('meta[charset], meta[http-equiv="Content-Type" i]')
    if charset_meta:
        page.charset = (charset_meta.attributes.get("charset") or charset_meta.attributes.get("content") or "").strip()

    if tree.css_first('link[rel*="icon" i]'):
        page.has_favicon = True

    title_node = tree.css_first("title")
    if title_node:
        page.title = re.sub(r"\s+", " ", title_node.text(strip=True))

    meta_desc = tree.css_first('meta[name="description" i]')
    if meta_desc:
        page.meta_description = re.sub(r"\s+", " ", (meta_desc.attributes.get("content") or "").strip())

    h1_node = tree.css_first("h1")
    if h1_node:
        page.h1 = re.sub(r"\s+", " ", h1_node.text(separator=" ", strip=True))

    canon_node = tree.css_first('link[rel="canonical" i]')
    if canon_node:
        page.canonical = (canon_node.attributes.get("href") or "").strip()

    robots_meta = tree.css_first('meta[name="robots" i]')
    if robots_meta:
        page.meta_robots = (robots_meta.attributes.get("content") or "").strip().lower()

    # Mixed content check on HTTPS pages
    is_https = (page.final_url or page.url).lower().startswith("https://")
    mixed: List[str] = []
    if is_https:
        for tag_sel, attr in (("img[src]", "src"), ("script[src]", "src"), ("iframe[src]", "src"), ('link[rel="stylesheet" i][href]', "href")):
            for n in tree.css(tag_sel):
                val = (n.attributes.get(attr) or "").strip()
                if val.lower().startswith("http://") and val not in mixed and len(mixed) < 10:
                    mixed.append(val[:140])
    page.mixed_content_urls = mixed

    # Images missing width/height (CLS risk)
    imgs = tree.css("img")
    page.images_total = len(imgs)
    missing_dims = 0
    for img in imgs:
        w = (img.attributes.get("width") or "").strip()
        h = (img.attributes.get("height") or "").strip()
        if not w or not h:
            missing_dims += 1
    page.images_missing_dims = missing_dims

    # Discover safe same-domain internal links
    links: List[str] = []
    seen_links: Set[str] = set()
    for a in tree.css("a[href]"):
        href = (a.attributes.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
            continue
        try:
            resolved = urljoin(page.final_url or page.url, href).split("#", 1)[0]
            if not is_safe_public_url(resolved):
                continue
            if extract_domain(resolved) != root_domain:
                continue
            parsed = urlparse(resolved)
            if _BINARY_EXT_RE.search(parsed.path or ""):
                continue
            canon = _canonical_url(resolved)
            if canon not in seen_links:
                seen_links.add(canon)
                links.append(canon)
                if len(links) >= 60:
                    break
        except Exception:
            continue
    page.internal_links = links

    # SPA / JS-rendered detection before decomposing scripts
    scripts = tree.css("script")
    has_spa_mount = any(tree.css_first(f"#{mid}") is not None for mid in _SPA_MOUNT_IDS)
    noscript_js_warn = any(
        "javascript" in (ns.text(strip=True) or "").lower()
        for ns in tree.css("noscript")
    )

    # Visible body word count & content hash (raw HTML dropped on return!)
    for bad in tree.css("script, style, noscript, svg, nav, footer"):
        bad.decompose()
    body = tree.body
    visible_text = re.sub(r"\s+", " ", body.text(separator=" ", strip=True)) if body else ""
    words = visible_text.split()
    page.word_count = len(words)
    if page.word_count >= 20:
        page.content_hash = hashlib.sha256(" ".join(words[:300]).lower().encode("utf-8")).hexdigest()[:16]

    if page.word_count < 30 and (has_spa_mount or noscript_js_warn or (page.word_count < 15 and len(scripts) >= 2)):
        page.is_js_rendered = True

    return page


def _parse_sitemap_urls(sitemap_xml: str, root_domain: str, limit: int = 30) -> List[str]:
    if not sitemap_xml:
        return []
    found: List[str] = []
    seen: Set[str] = set()
    for m in re.finditer(r"<loc>\s*(https?://[^<\s]+)\s*</loc>", sitemap_xml, re.I):
        u = m.group(1).strip()
        if not is_safe_public_url(u) or extract_domain(u) != root_domain:
            continue
        if _BINARY_EXT_RE.search(urlparse(u).path or ""):
            continue
        canon = _canonical_url(u)
        if canon not in seen:
            seen.add(canon)
            found.append(canon)
            if len(found) >= limit:
                break
    return found


def crawl_site_for_audit(
    start_url: str,
    cached_home_html: Optional[str] = None,
    cached_home_headers: Optional[Dict[str, str]] = None,
    max_pages: int = 6,
    max_workers: int = 4,
    total_budget_sec: float = 6.0,
    stop_event: Optional[Any] = None,
    page_fetcher: Optional[Callable[[str, float], Dict[str, Any]]] = None,
) -> SiteCrawlResult:
    """
    Crawls up to `max_pages` pages on `start_url`'s root domain within `total_budget_sec`,
    reusing `cached_home_html` / `cached_home_headers` for the homepage and checking
    discovered internal links for 4xx/5xx broken links and redirect chains.
    """
    t_start = time.perf_counter()
    root_domain = extract_domain(start_url)
    result = SiteCrawlResult(root_url=start_url, root_domain=root_domain)

    if not start_url or not root_domain or not is_safe_public_url(start_url):
        return result

    fetcher = page_fetcher or _default_page_fetcher
    home_canon = _canonical_url(start_url)

    # 1. Parse or fetch homepage
    if cached_home_html is not None:
        home_page = _parse_crawled_page(
            url=home_canon,
            final_url=start_url,
            status_code=200 if cached_home_html else 0,
            html=cached_home_html,
            headers=cached_home_headers or {},
            root_domain=root_domain,
        )
    else:
        raw_home = fetcher(start_url, min(3.5, total_budget_sec))
        home_page = _parse_crawled_page(
            url=home_canon,
            final_url=raw_home.get("final_url") or start_url,
            status_code=int(raw_home.get("status_code") or 0),
            html=raw_home.get("html") or "",
            headers=raw_home.get("headers") or {},
            root_domain=root_domain,
            redirect_hops=int(raw_home.get("redirect_hops") or 0),
            redirect_chain=raw_home.get("redirect_chain") or [],
            is_redirect_loop=bool(raw_home.get("is_redirect_loop", False)),
            ttfb_seconds=float(raw_home.get("ttfb_seconds") or 0.0),
        )

    result.pages.append(home_page)
    if max_pages <= 1 or not home_page.status_code or home_page.status_code >= 400 or (stop_event and stop_event.is_set()):
        result.elapsed_seconds = round(time.perf_counter() - t_start, 2)
        return result

    # 2. Best-effort robots.txt & sitemap.xml check (only if budget remains)
    parsed_root = urlparse(start_url)
    origin = f"{parsed_root.scheme}://{parsed_root.netloc}"
    rp = RobotFileParser()
    robots_loaded = False
    sitemap_urls: List[str] = []

    if (time.perf_counter() - t_start) < (total_budget_sec * 0.4) and not (stop_event and stop_event.is_set()):
        try:
            rb = fetcher(f"{origin}/robots.txt", 1.8)
            if rb.get("status_code") == 200 and rb.get("html"):
                rp.parse(rb["html"].splitlines())
                robots_loaded = True
        except Exception:
            pass
        try:
            sm = fetcher(f"{origin}/sitemap.xml", 1.8)
            if sm.get("status_code") == 200 and sm.get("html"):
                sitemap_urls = _parse_sitemap_urls(sm["html"], root_domain, limit=30)
                result.sitemap_urls_found = len(sitemap_urls)
        except Exception:
            pass

    # 3. Build deduplicated crawl frontier (homepage internal links + sitemap URLs)
    visited: Set[str] = {home_canon}
    frontier: List[str] = []
    for cand in list(home_page.internal_links) + sitemap_urls:
        if cand in visited:
            continue
        if robots_loaded and not rp.can_fetch("*", cand):
            if cand not in result.robots_blocked_urls:
                result.robots_blocked_urls.append(cand)
            continue
        visited.add(cand)
        frontier.append(cand)
        if len(frontier) >= max(0, max_pages - 1):
            break

    # 4. Concurrent bounded fetch of frontier pages within total_budget_sec
    if frontier and not (stop_event and stop_event.is_set()):
        def _fetch_one(target_url: str) -> CrawledPage:
            rem = max(0.8, total_budget_sec - (time.perf_counter() - t_start))
            raw = fetcher(target_url, min(3.0, rem))
            return _parse_crawled_page(
                url=target_url,
                final_url=raw.get("final_url") or target_url,
                status_code=int(raw.get("status_code") or 0),
                html=raw.get("html") or "",
                headers=raw.get("headers") or {},
                root_domain=root_domain,
                redirect_hops=int(raw.get("redirect_hops") or 0),
                redirect_chain=raw.get("redirect_chain") or [],
                is_redirect_loop=bool(raw.get("is_redirect_loop", False)),
                ttfb_seconds=float(raw.get("ttfb_seconds") or 0.0),
            )

        with ThreadPoolExecutor(max_workers=min(max_workers, len(frontier))) as pool:
            futs = {}
            for u in frontier:
                if (time.perf_counter() - t_start) >= total_budget_sec or (stop_event and stop_event.is_set()):
                    break
                futs[pool.submit(_fetch_one, u)] = u
            for fut in as_completed(futs):
                if (stop_event and stop_event.is_set()):
                    break
                try:
                    p = fut.result()
                    result.pages.append(p)
                    if p.status_code >= 400:
                        result.broken_links.append({"url": p.url, "status_code": p.status_code})
                except Exception:
                    continue

    result.elapsed_seconds = round(time.perf_counter() - t_start, 2)
    return result
