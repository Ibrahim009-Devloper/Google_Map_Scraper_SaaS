"""
Optional Open PageRank API client for Domain Authority / PageRank lookup.
Strictly opt-in (run_open_pagerank=True) so API quota is never wasted automatically.
"""

import os
from typing import Optional
from urllib.parse import urlparse
from pydantic import BaseModel, Field

try:
    from curl_cffi import requests
except ImportError:
    import requests

from backend.seo_audit.config import OPEN_PAGERANK_API_KEY, OPEN_PAGERANK_PROXY

OPEN_PAGERANK_ENDPOINT = "https://openpagerank.com/api/v1.0/getPageRank"


class OpenPageRankResult(BaseModel):
    """Domain authority / PageRank snapshot from Open PageRank."""
    domain: str = ""
    page_rank_decimal: Optional[float] = None
    page_rank_integer: Optional[int] = None
    rank: Optional[str] = None
    status: str = Field(default="Not Checked", description="'Completed', 'Unavailable', 'Not Checked'")
    details: str = ""


def _extract_domain(url_or_domain: str) -> str:
    clean = (url_or_domain or "").strip().lower()
    if not clean:
        return ""
    if "://" in clean:
        clean = urlparse(clean).netloc
    clean = clean.split(":")[0].replace("www.", "").strip()
    return clean


def fetch_open_pagerank(
    url_or_domain: str,
    api_key: Optional[str] = None,
    timeout: float = 5.0,
) -> OpenPageRankResult:
    """Fetches domain PageRank from Open PageRank API. Never raises."""
    domain = _extract_domain(url_or_domain)
    if not domain:
        return OpenPageRankResult(status="Unavailable", details="Invalid domain")

    resolved_key = (api_key or OPEN_PAGERANK_API_KEY or os.getenv("OPEN_PAGERANK_API_KEY", "")).strip()
    if not resolved_key:
        return OpenPageRankResult(
            domain=domain,
            status="Unavailable",
            details="Open PageRank service is currently unavailable on this server.",
        )

    proxies = {"http": OPEN_PAGERANK_PROXY, "https": OPEN_PAGERANK_PROXY} if OPEN_PAGERANK_PROXY else None
    try:
        resp = requests.get(
            OPEN_PAGERANK_ENDPOINT,
            params={"domains[]": domain},
            headers={"API-OPR": resolved_key, "Accept": "application/json"},
            proxies=proxies,
            timeout=timeout,
        )
        if resp.status_code != 200:
            return OpenPageRankResult(
                domain=domain,
                status="Unavailable",
                details=f"Open PageRank API returned HTTP {resp.status_code}",
            )
        data = resp.json()
        items = data.get("response") or []
        if not items:
            return OpenPageRankResult(
                domain=domain,
                status="Unavailable",
                details="No PageRank record returned",
            )
        item = items[0]
        pr_dec = item.get("page_rank_decimal")
        pr_int = item.get("page_rank_integer")
        rank_str = str(item.get("rank")) if item.get("rank") is not None else None
        return OpenPageRankResult(
            domain=domain,
            page_rank_decimal=float(pr_dec) if pr_dec is not None else None,
            page_rank_integer=int(pr_int) if pr_int is not None else None,
            rank=rank_str,
            status="Completed",
            details=f"PageRank {pr_dec}/10" if pr_dec is not None else "Completed",
        )
    except Exception as exc:
        return OpenPageRankResult(
            domain=domain,
            status="Unavailable",
            details=f"Open PageRank request failed: {exc}",
        )
