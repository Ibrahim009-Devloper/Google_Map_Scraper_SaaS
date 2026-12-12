"""
Lightweight, zero-browser Deep Probe helpers for Website Intelligence:
1. Public ATS JSON API prober (Greenhouse, Lever, Ashby, Workable) — reads real open job titles
   even when the ATS HTML page is a client-side JS SPA.
2. Deep Product Catalog prober (Shopify suggest/products JSON, WooCommerce Store API, generic
   /search?q= & /?s= endpoints) — finds deep-catalog products (e.g. avocado, honey, medicine)
   not shown on the homepage.
3. Full-page targeted snippet extractor — scans full HTML text beyond the first 90 words so
   job titles or product listings further down a /careers or /shop page are never truncated.
"""

from __future__ import annotations

import json
import re
from typing import Callable, List, Optional, Tuple
from urllib.parse import quote_plus, urljoin, urlparse

try:
    from selectolax.lexbor import LexborHTMLParser as HTMLParser
except ImportError:
    from selectolax.parser import HTMLParser


_STOP_WORDS = {
    "online", "website", "websites", "store", "stores", "shop", "shops",
    "with", "and", "the", "for", "from", "that", "who", "are", "their",
    "hiring", "recruiting", "vacancies", "vacancy", "jobs", "job", "openings",
    "positions", "roles", "sell", "sells", "selling", "buy", "fruit", "products",
    "product", "services", "service", "processing", "people", "bring",
}


def extract_search_terms(labels: List[str]) -> List[str]:
    """Extracts clean, searchable product/role keywords from niche_labels."""
    terms: List[str] = []
    seen: set[str] = set()
    for lbl in labels or []:
        cleaned = re.sub(
            r"\b(?:hiring|recruiting|job\s+vacancies|vacancies|openings|online|on\s+their\s+website)\b",
            " ",
            lbl,
            flags=re.I,
        )
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.;:-")
        if cleaned and len(cleaned) >= 3 and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            terms.append(cleaned)
        # Also add core single words (e.g. "avocado" from "avocado fruit", "analyst" from "data analyst")
        for tok in re.findall(r"[a-zA-Z0-9\u0980-\u09ff]{4,}", cleaned):
            low = tok.lower()
            if low not in _STOP_WORDS and low not in seen:
                seen.add(low)
                terms.append(tok)
    return terms[:5]


def extract_targeted_snippets(html: str, labels: List[str], max_snippets: int = 6) -> List[str]:
    """
    Scans the FULL HTML text (not just first 90 words) for headings, links, or text blocks
    mentioning any token from `labels` (or close role synonyms like analyst/engineer/developer).
    Returns concise verbatim snippets from the page.
    """
    if not html or not labels:
        return []
    terms = extract_search_terms(labels)
    if not terms:
        return []

    # Build regex matching any meaningful term (singular/plural tolerant)
    pat_parts = []
    for t in terms:
        base = t.rstrip("s") if len(t) > 4 and t.lower().endswith("s") else t
        pat_parts.append(re.escape(base))
    term_re = re.compile(r"\b(?:" + "|".join(pat_parts) + r")[a-z]*\b", re.I)

    tree = HTMLParser(html)
    for bad in tree.css("script, style, noscript, svg"):
        bad.decompose()

    snippets: List[str] = []
    seen_low: set[str] = set()

    # Check structured elements first (headings, links, list items, cards)
    for node in tree.css("h1, h2, h3, h4, a, li, p, td, span"):
        txt = re.sub(r"\s+", " ", node.text(separator=" ", strip=True))
        if not txt or len(txt) < 4 or len(txt) > 220:
            continue
        if term_re.search(txt):
            low = txt.lower()
            if low not in seen_low:
                seen_low.add(low)
                clean_txt = txt if len(txt) <= 160 else txt[:160].rsplit(" ", 1)[0].rstrip(".,;:") + "..."
                snippets.append(clean_txt)
                if len(snippets) >= max_snippets:
                    return snippets

    # Fallback: scan full body text around matches
    if not snippets and tree.body is not None:
        body = re.sub(r"\s+", " ", tree.body.text(separator=" ", strip=True))
        for m in term_re.finditer(body):
            start = max(0, m.start() - 45)
            end = min(len(body), m.end() + 75)
            chunk = body[start:end].strip()
            low = chunk.lower()
            if chunk and low not in seen_low:
                seen_low.add(low)
                snippets.append(chunk)
                if len(snippets) >= max_snippets:
                    break

    return snippets


def detect_ats_api_urls(html: str, page_url: str = "") -> List[Tuple[str, str, str]]:
    """
    Detects public ATS job-board links/embeds (Greenhouse, Lever, Ashby, Workable) in HTML or URL
    and returns tuples of (ats_name, api_url, human_board_url).
    """
    blob = (html or "") + "\n" + (page_url or "")
    found: List[Tuple[str, str, str]] = []
    seen: set[str] = set()

    patterns = [
        # Greenhouse: boards.greenhouse.io/slug or job-boards.greenhouse.io/slug or greenhouse.io/embed/job_board?for=slug
        (
            "greenhouse",
            r"(?:boards|job-boards)\.(?:eu\.)?greenhouse\.io/([a-zA-Z0-9_\-]+)",
            lambda s: (f"https://boards-api.greenhouse.io/v1/boards/{s}/jobs", f"https://boards.greenhouse.io/{s}"),
        ),
        (
            "greenhouse",
            r"greenhouse\.io/embed/job_board\?for=([a-zA-Z0-9_\-]+)",
            lambda s: (f"https://boards-api.greenhouse.io/v1/boards/{s}/jobs", f"https://boards.greenhouse.io/{s}"),
        ),
        # Lever: jobs.lever.co/slug or jobs.eu.lever.co/slug
        (
            "lever",
            r"jobs\.(?:eu\.)?lever\.co/([a-zA-Z0-9_\-]+)",
            lambda s: (f"https://api.lever.co/v0/postings/{s}?mode=json", f"https://jobs.lever.co/{s}"),
        ),
        # Ashby: jobs.ashbyhq.com/slug
        (
            "ashby",
            r"jobs\.ashbyhq\.com/([a-zA-Z0-9_\-]+)",
            lambda s: (f"https://api.ashbyhq.com/posting-api/job-board/{s}", f"https://jobs.ashbyhq.com/{s}"),
        ),
        # Workable: apply.workable.com/slug
        (
            "workable",
            r"apply\.workable\.com/([a-zA-Z0-9_\-]+)",
            lambda s: (f"https://apply.workable.com/api/v1/widget/accounts/{s}", f"https://apply.workable.com/{s}"),
        ),
    ]

    for ats_name, pat, builder in patterns:
        for m in re.finditer(pat, blob, re.I):
            slug = (m.group(1) or "").strip()
            if not slug or slug.lower() in {"embed", "api", "v1", "v0", "jobs", "careers"}:
                continue
            api_url, board_url = builder(slug)
            if api_url not in seen:
                seen.add(api_url)
                found.append((ats_name, api_url, board_url))
    return found[:3]


def probe_ats_jobs(
    html: str,
    page_url: str,
    niche_labels: List[str],
    fetcher: Callable[[str], Optional[str]],
) -> Tuple[Optional[str], List[str]]:
    """
    Queries detected public ATS JSON APIs and extracts matching (or top) job titles.
    Returns (board_or_job_url, list_of_verbatim_job_title_strings).
    """
    ats_list = detect_ats_api_urls(html, page_url)
    if not ats_list:
        return None, []

    terms = extract_search_terms(niche_labels)
    term_re = None
    if terms:
        pat_parts = [re.escape(t.rstrip("s") if len(t) > 4 and t.lower().endswith("s") else t) for t in terms]
        term_re = re.compile(r"\b(?:" + "|".join(pat_parts) + r")[a-z]*\b", re.I)

    for ats_name, api_url, board_url in ats_list:
        try:
            raw = fetcher(api_url)
            if not raw or not raw.strip().startswith(("{", "[")):
                continue
            data = json.loads(raw)
        except Exception:
            continue

        titles: List[Tuple[str, str]] = []
        if ats_name == "greenhouse" and isinstance(data, dict):
            for j in (data.get("jobs") or [])[:150]:
                if isinstance(j, dict) and j.get("title"):
                    titles.append((str(j["title"]).strip(), str(j.get("absolute_url") or board_url)))
        elif ats_name == "lever" and isinstance(data, list):
            for j in data[:150]:
                if isinstance(j, dict) and j.get("text"):
                    titles.append((str(j["text"]).strip(), str(j.get("hostedUrl") or board_url)))
        elif ats_name == "ashby" and isinstance(data, dict):
            for j in (data.get("jobs") or [])[:150]:
                if isinstance(j, dict) and j.get("title"):
                    titles.append((str(j["title"]).strip(), str(j.get("jobUrl") or board_url)))
        elif ats_name == "workable" and isinstance(data, dict):
            for j in (data.get("jobs") or [])[:150]:
                if isinstance(j, dict) and j.get("title"):
                    titles.append((str(j["title"]).strip(), str(j.get("url") or board_url)))

        if not titles:
            continue

        if term_re:
            matched = [(t, u) for t, u in titles if term_re.search(t)]
            if matched:
                return matched[0][1], [f"Open role: {t}" for t, _ in matched[:8]]
        # Even if no direct keyword match, return sample open roles so Verifier sees real board content
        return board_url, [f"Open role: {t}" for t, _ in titles[:10]]

    return None, []


def probe_product_catalog(
    base_url: str,
    platform: str,
    niche_labels: List[str],
    fetcher: Callable[[str], Optional[str]],
) -> Tuple[Optional[str], List[str]]:
    """
    Lightweight deep-catalog product lookup for online stores (Shopify, WooCommerce, or generic search).
    Returns (product_or_search_url, verbatim_product_snippets).
    """
    if not base_url or not niche_labels:
        return None, []

    terms = extract_search_terms(niche_labels)
    if not terms:
        return None, []
    # Prefer the most specific single-word or 2-word product query (e.g. "avocado" over "avocado fruit")
    primary_query = terms[0]
    for t in terms:
        if " " not in t and len(t) >= 4:
            primary_query = t
            break

    parsed = urlparse(base_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    q_enc = quote_plus(primary_query)
    plat_low = (platform or "").lower()
    term_re = re.compile(re.escape(primary_query.rstrip("s") if len(primary_query) > 4 and primary_query.lower().endswith("s") else primary_query), re.I)

    # 1. Shopify Predictive Search JSON (fast, works on almost all Shopify stores)
    if "shopify" in plat_low or plat_low in ("", "custom", "unknown"):
        suggest_url = f"{origin}/search/suggest.json?q={q_enc}&resources[type]=product&resources[limit]=5"
        try:
            raw = fetcher(suggest_url)
            if raw and raw.strip().startswith("{"):
                data = json.loads(raw)
                prods = (((data.get("resources") or {}).get("results") or {}).get("products") or [])
                hits = []
                first_url = None
                for p in prods[:5]:
                    title = str(p.get("title") or "").strip()
                    p_url = urljoin(origin, str(p.get("url") or ""))
                    price = p.get("price")
                    if title and term_re.search(title):
                        if not first_url:
                            first_url = p_url
                        hits.append(f"Product: {title}" + (f" ({price})" if price else ""))
                if hits:
                    return first_url or suggest_url, hits
        except Exception:
            pass

    # 2. WooCommerce Store API (fast, works on modern WooCommerce stores)
    if "woo" in plat_low or "wordpress" in plat_low or plat_low in ("", "custom", "unknown"):
        wc_url = f"{origin}/wp-json/wc/store/v1/products?search={q_enc}&per_page=5"
        try:
            raw = fetcher(wc_url)
            if raw and raw.strip().startswith("["):
                data = json.loads(raw)
                hits = []
                first_url = None
                for p in data[:5]:
                    if not isinstance(p, dict):
                        continue
                    title = str(p.get("name") or "").strip()
                    p_url = str(p.get("permalink") or wc_url)
                    if title and term_re.search(title):
                        if not first_url:
                            first_url = p_url
                        hits.append(f"Product: {title}")
                if hits:
                    return first_url or wc_url, hits
        except Exception:
            pass

    # 3. Generic Store Search Page (/search?q=<term> or /?s=<term>)
    for search_path in (f"/search?q={q_enc}", f"/?s={q_enc}"):
        s_url = f"{origin}{search_path}"
        try:
            html = fetcher(s_url)
            if not html or len(html) < 400:
                continue
            low_html = html.lower()
            # Guard against "no results found" pages
            if re.search(r"\b(?:0\s+results|no\s+results\s+found|no\s+products\s+found|nothing\s+found|sorry,\s+no)\b", low_html):
                continue
            # Require the product term + e-commerce price/cart cues on the search results page
            if term_re.search(html) and re.search(r"(?:£|\$|€|add\s+to\s+(?:cart|bag|basket)|in\s+stock|product)", low_html):
                snippets = extract_targeted_snippets(html, [primary_query], max_snippets=4)
                if snippets:
                    return s_url, snippets
        except Exception:
            continue

    return None, []
