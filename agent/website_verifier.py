"""
2-Stage Parallel Missing Website Discovery & Verification Engine.

Checks businesses marked as "No Website" on Google Maps using:
- Stage 1 (Unlimited & fast, parallel): DNS domain guessing + Overture Maps (optional duckdb)
- Stage 2 (Rate-limited, parallel): OpenStreetMap Overpass API + DuckDuckGo Search

Every candidate URL is fetched and verified against the business's phone number
(last 8 digits) or postcode before being accepted. Runs with 10 concurrent async workers.
"""

from __future__ import annotations

import asyncio
import logging
import re
import socket
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlparse

from curl_cffi.requests import AsyncSession

from agent.schemas import LeadItem
from agent.web_enricher import is_safe_public_url

logger = logging.getLogger(__name__)

try:
    import duckdb  # type: ignore
except ImportError:
    duckdb = None

try:
    from ddgs import DDGS  # type: ignore
except ImportError:
    try:
        from duckduckgo_search import DDGS  # type: ignore
    except ImportError:
        DDGS = None

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
DEFAULT_TLDS = [".co.uk", ".com", ".uk", ".net", ".org"]

_TLDS_BY_COUNTRY: Dict[str, List[str]] = {
    "gb": [".co.uk", ".com", ".uk", ".net", ".org"],
    "us": [".com", ".net", ".org", ".co"],
    "ca": [".ca", ".com", ".net", ".org"],
    "au": [".com.au", ".com", ".net.au", ".org"],
    "bd": [".com.bd", ".com", ".net", ".org"],
    "in": [".in", ".co.in", ".com", ".org"],
    "ae": [".ae", ".com", ".net"],
}

# Directory & social media domains that are never a business's own website
BLACKLIST_DOMAINS = {
    "facebook.com", "fb.com", "instagram.com", "linkedin.com", "twitter.com", "x.com",
    "yelp.com", "yell.com", "yellowpages.com", "yellowpages.ca", "yellowpages.com.au",
    "tripadvisor.com", "trustpilot.com", "checkatrade.com", "bark.com", "thomsonlocal.com",
    "192.com", "cylex-uk.co.uk", "cylex.co.uk", "cylex.de", "freeindex.co.uk",
    "youtube.com", "tiktok.com", "pinterest.com", "google.com", "apple.com",
    "wikipedia.org", "gov.uk", "nhs.uk", "companieshouse.gov.uk", "cqc.org.uk",
    "chamberofcommerce.uk", "bluedentists.co.uk", "uksmallbusinessdirectory.co.uk",
    "scoot.co.uk", "hotfrog.co.uk", "hotfrog.com", "hotfrog.com.au",
    "bing.com", "yahoo.com", "duckduckgo.com",
    # UK & global directory / aggregator sites observed in DDG verifier
    "bizseek.co.uk", "bizzr.uk", "sbruk.com", "tradehand.com", "provenexpert.com",
    "ukplumberspot.com", "locaji.co.uk", "eatwithnia.com", "cybo.com", "brownbook.net",
    "infobel.com", "opendi.co.uk", "near.co.uk", "misterwhat.co.uk", "touchlocal.com",
    "truelocal.com.au", "canpages.ca", "mapquest.com", "foursquare.com", "nextdoor.com",
    "trustatrader.com", "ratedpeople.com", "mybuilder.com", "yably.co.uk",
    "gelbeseiten.de", "dasoertliche.de", "11880.com", "sluurpy.co.uk",
    "restaurantguru.com", "menupix.com", "zomato.com", "ubereats.com",
    "deliveroo.co.uk", "just-eat.co.uk", "doordash.com", "grubhub.com",
    "wanderlog.com", "usmapiz.org", "unilocal.co.uk", "sydney.com",
    "indiecoffee.london", "bestcoffee.guide", "europeancoffeetrip.com",
    "timeout.com", "eater.com", "theinfatuation.com", "designmynight.com",
    "squaremeal.co.uk", "goodfoodguide.co.uk", "culturetrip.com", "happycow.net",
}

_DIRECTORY_PATH_RE = re.compile(
    r"/(?:services/provider|greater-[a-z]+|plumbers?/uk|plumber/[a-z]+|dentists?/[a-z]+|directory|listing|business-directory)/",
    re.I,
)


def tlds_for_country(country_code: Optional[str]) -> List[str]:
    cc = (country_code or "").strip().lower()
    return _TLDS_BY_COUNTRY.get(cc, DEFAULT_TLDS)


def is_valid_business_domain(url: str) -> bool:
    """Returns True if URL is a public, non-directory/non-social business domain."""
    if not url or not is_safe_public_url(url):
        return False
    try:
        parsed = urlparse(url)
        domain = parsed.netloc.lower().split(":")[0]
        if domain.startswith("www."):
            domain = domain[4:]
        if not domain:
            return False
        for blocked in BLACKLIST_DOMAINS:
            if domain == blocked or domain.endswith("." + blocked):
                return False
        if _DIRECTORY_PATH_RE.search(parsed.path or ""):
            return False
        return True
    except Exception:
        return False


def normalize_phone(phone: Optional[str]) -> str:
    """Extracts the last 8 digits of a phone number for matching."""
    if not phone:
        return ""
    digits = re.sub(r"\D", "", phone)
    return digits[-8:] if len(digits) >= 8 else digits


def extract_postcode(address: Optional[str]) -> Optional[str]:
    """Extracts UK/US/CA postcode from a street address when present."""
    if not address:
        return None
    # UK postcode (e.g. M1 4BT, E1 6AN, SW1A 1AA)
    uk_m = re.search(r"\b([A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2})\b", address, re.I)
    if uk_m:
        return uk_m.group(1).strip()
    # US ZIP (5 digits)
    us_m = re.search(r"\b(\d{5})(?:-\d{4})?\b", address)
    if us_m:
        return us_m.group(1)
    # Canada postcode (e.g. M5V 2T6)
    ca_m = re.search(r"\b([A-Z]\d[A-Z]\s*\d[A-Z]\d)\b", address, re.I)
    if ca_m:
        return ca_m.group(1).strip()
    return None


def generate_candidate_domains(business_name: str, tlds: Optional[List[str]] = None) -> List[str]:
    """Generates plausible domain names from a business name."""
    use_tlds = tlds or DEFAULT_TLDS
    clean_name = re.sub(r"\b(ltd|limited|llc|inc|plc|co|uk)\b", "", business_name.lower())
    words = re.findall(r"[a-z0-9]+", clean_name)
    if not words:
        return []

    slugs = {"".join(words)}
    if len(words) > 1:
        slugs.add("-".join(words))

    candidates: List[str] = []
    for base in slugs:
        if len(base) < 4:
            continue
        for tld in use_tlds:
            candidates.append(f"{base}{tld}")
    return candidates


async def verify_website_content(
    session: AsyncSession,
    url: str,
    phone: Optional[str] = None,
    postcode: Optional[str] = None,
) -> bool:
    """Fetches a candidate homepage and confirms phone number or postcode matches."""
    if not is_valid_business_domain(url):
        return False

    target_phone = normalize_phone(phone)
    target_postcode = postcode.strip().lower() if postcode else ""
    if not target_phone and not target_postcode:
        return False

    try:
        resp = await session.get(url, timeout=6, allow_redirects=True)
        if resp.status_code != 200 or not resp.text:
            return False

        html_lower = resp.text.lower()
        if target_phone:
            html_digits = re.sub(r"[\s\-\(\)\.]", "", html_lower)
            if target_phone in html_digits:
                return True

        if target_postcode and target_postcode in html_lower:
            return True
    except Exception:
        return False

    return False


def _query_overture_sync(lat: float, lon: float, delta: float = 0.001) -> List[str]:
    """Queries Overture Maps S3 Parquet via DuckDB if duckdb is installed."""
    if duckdb is None:
        return []
    urls: List[str] = []
    con = None
    try:
        con = duckdb.connect()
        con.execute("INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2';")
        query = f"""
            SELECT websites
            FROM read_parquet('s3://overturemaps-us-west-2/release/2024-09-18.0/theme=places/type=place/*', filename=false, hive_partitioning=1)
            WHERE bbox.xmin BETWEEN {lon - delta} AND {lon + delta}
              AND bbox.ymin BETWEEN {lat - delta} AND {lat + delta}
              AND websites IS NOT NULL
            LIMIT 10;
        """
        rows = con.execute(query).fetchall()
        for row in rows:
            if row[0]:
                for site in row[0]:
                    if site:
                        urls.append(site if site.startswith("http") else f"https://{site}")
    except Exception:
        pass
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass
    return list(set(urls))


async def search_overture(
    session: AsyncSession,
    lat: Optional[float],
    lon: Optional[float],
    phone: Optional[str],
    postcode: Optional[str],
) -> Optional[Dict[str, str]]:
    if duckdb is None or lat is None or lon is None:
        return None
    urls = await asyncio.to_thread(_query_overture_sync, lat, lon)
    for url in urls:
        if await verify_website_content(session, url, phone, postcode):
            return {"website": url, "source": "Overture Maps"}
    return None


async def search_dns_guessing(
    session: AsyncSession,
    business_name: str,
    phone: Optional[str],
    postcode: Optional[str],
    tlds: Optional[List[str]] = None,
) -> Optional[Dict[str, str]]:
    candidates = generate_candidate_domains(business_name, tlds=tlds)
    for domain in candidates:
        try:
            await asyncio.to_thread(socket.gethostbyname, domain)
            url = f"https://{domain}"
            if await verify_website_content(session, url, phone, postcode):
                return {"website": url, "source": "DNS Guessing"}
        except socket.gaierror:
            continue
    return None


async def search_openstreetmap(
    session: AsyncSession,
    lat: Optional[float],
    lon: Optional[float],
    phone: Optional[str],
    postcode: Optional[str],
) -> Optional[Dict[str, str]]:
    if lat is None or lon is None:
        return None

    query = f"""
    [out:json][timeout:10];
    (
      node(around:60,{lat},{lon})["website"];
      way(around:60,{lat},{lon})["website"];
      node(around:60,{lat},{lon})["contact:website"];
      way(around:60,{lat},{lon})["contact:website"];
    );
    out tags;
    """
    try:
        resp = await session.post(OVERPASS_URL, data={"data": query}, timeout=10)
        if resp.status_code == 200:
            elements = resp.json().get("elements", [])
            for el in elements:
                tags = el.get("tags", {})
                url = tags.get("website") or tags.get("contact:website")
                if url:
                    url = url if url.startswith("http") else f"https://{url}"
                    if await verify_website_content(session, url, phone, postcode):
                        return {"website": url, "source": "OpenStreetMap"}
    except Exception:
        pass
    return None


def _query_ddg_sync(business_name: str, postcode: Optional[str]) -> List[str]:
    """Returns up to 5 candidate business URLs from DuckDuckGo."""
    if DDGS is None:
        return []
    urls: List[str] = []
    search_query = f'"{business_name}" {postcode or ""}'.strip()
    try:
        with DDGS() as ddgs:
            results = ddgs.text(search_query, max_results=5)
            for r in results:
                href = r.get("href")
                if href and is_valid_business_domain(href):
                    urls.append(href)
    except Exception:
        pass
    return urls


async def search_duckduckgo(
    session: AsyncSession,
    business_name: str,
    phone: Optional[str],
    postcode: Optional[str],
) -> Optional[Dict[str, str]]:
    if DDGS is None:
        return None
    urls = await asyncio.to_thread(_query_ddg_sync, business_name, postcode)
    for url in urls:
        if await verify_website_content(session, url, phone, postcode):
            return {"website": url, "source": "DuckDuckGo"}
    return None


async def verify_missing_website(
    business_name: str,
    lat: Optional[float] = None,
    lon: Optional[float] = None,
    phone: Optional[str] = None,
    postcode: Optional[str] = None,
    tlds: Optional[List[str]] = None,
    session: Optional[AsyncSession] = None,
) -> Dict[str, Optional[str]]:
    """Checks a single 'No Website' business across Stage 1 & Stage 2 sources."""
    async def _run(sess: AsyncSession) -> Dict[str, Optional[str]]:
        # Stage 1: Unlimited & fast (parallel)
        stage1_results = await asyncio.gather(
            search_dns_guessing(sess, business_name, phone, postcode, tlds=tlds),
            search_overture(sess, lat, lon, phone, postcode),
            return_exceptions=True,
        )
        for res in stage1_results:
            if isinstance(res, dict) and res.get("website"):
                return {
                    "status": "Website Found (Verified)",
                    "website": res["website"],
                    "source": res["source"],
                }

        # Stage 2: Rate-limited sources (parallel)
        stage2_results = await asyncio.gather(
            search_openstreetmap(sess, lat, lon, phone, postcode),
            search_duckduckgo(sess, business_name, phone, postcode),
            return_exceptions=True,
        )
        for res in stage2_results:
            if isinstance(res, dict) and res.get("website"):
                return {
                    "status": "Website Found (Verified)",
                    "website": res["website"],
                    "source": res["source"],
                }

        return {
            "status": "No Website Confirmed",
            "website": None,
            "source": None,
        }

    if session is not None:
        return await _run(session)
    async with AsyncSession(impersonate="chrome120") as own_session:
        return await _run(own_session)


async def _verify_batch_async(
    leads: List[LeadItem],
    country_code: Optional[str],
    max_workers: int,
    stop_event: Optional[Any],
    on_lead_verified: Optional[Callable[[LeadItem, Dict[str, Optional[str]]], None]],
) -> List[LeadItem]:
    tlds = tlds_for_country(country_code)
    sem = asyncio.Semaphore(max(1, max_workers))

    async with AsyncSession(impersonate="chrome120") as session:
        async def _worker(lead: LeadItem) -> LeadItem:
            if stop_event and stop_event.is_set():
                return lead
            async with sem:
                if stop_event and stop_event.is_set():
                    return lead
                postcode = extract_postcode(lead.address)
                res = await verify_missing_website(
                    business_name=lead.name,
                    lat=lead.lat,
                    lon=lead.lon,
                    phone=lead.phone,
                    postcode=postcode,
                    tlds=tlds,
                    session=session,
                )
                if res.get("website"):
                    lead.website_status = "Has Own Website"
                    lead.website_url = res["website"]
                    print(
                        f"    -> [Website Verifier] Discovered hidden website for '{lead.name}': "
                        f"{res['website']} ({res.get('source')})",
                        flush=True,
                    )
                if on_lead_verified:
                    try:
                        on_lead_verified(lead, res)
                    except Exception:
                        pass
                return lead

        await asyncio.gather(*(_worker(lead) for lead in leads), return_exceptions=True)
    return leads


def verify_missing_websites_concurrently(
    leads: List[LeadItem],
    country_code: Optional[str] = "gb",
    max_workers: int = 10,
    stop_event: Optional[Any] = None,
    on_lead_verified: Optional[Callable[[LeadItem, Dict[str, Optional[str]]], None]] = None,
) -> List[LeadItem]:
    """
    Synchronous entrypoint (safe inside ThreadPoolExecutor workers) that runs
    up to `max_workers` (default 10) concurrent async tasks to verify 'No Website' leads.
    """
    targets = [l for l in leads if l.website_status == "No Website" and (l.phone or l.address)]
    if not targets or (stop_event and stop_event.is_set()):
        return leads

    asyncio.run(
        _verify_batch_async(
            leads=targets,
            country_code=country_code,
            max_workers=max_workers,
            stop_event=stop_event,
            on_lead_verified=on_lead_verified,
        )
    )
    return leads
