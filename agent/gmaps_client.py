"""
Google Maps Reverse API Client.
Constructs internal protobuf parameters and queries Google Maps reverse API
using curl_cffi with browser impersonation and simulated sidebar scrolling.
"""

import time
import random
from typing import List, Optional, Callable, Any
from urllib.parse import quote

from curl_cffi import requests

from config import DEFAULT_IMPERSONATE, DEFAULT_TIMEOUT, DEFAULT_MAX_PAGES_PER_SEARCH
from proxy_manager import get_proxy_manager, record_job_proxy_event, redact_proxy_text
from agent.schemas import LeadItem
from agent.gmaps_parser import parse_gmaps_leads


FINGERPRINT_PROFILES: List[dict] = [
    {
        "impersonate": "chrome124",
        "user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
        "accept_language": "en-US,en;q=0.9",
        "sec_ch_ua": '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
        "sec_ch_ua_mobile": "?0",
        "sec_ch_ua_platform": '"Windows"',
    },
    {
        "impersonate": "chrome120",
        "user_agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "accept_language": "en-US,en;q=0.9",
        "sec_ch_ua": '"Not_A Brand";v="8", "Chromium";v="120", "Google Chrome";v="120"',
        "sec_ch_ua_mobile": "?0",
        "sec_ch_ua_platform": '"macOS"',
    },
    {
        "impersonate": "chrome116",
        "user_agent": (
            "Mozilla/5.0 (X11; Linux x86_64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/116.0.0.0 Safari/537.36"
        ),
        "accept_language": "en-GB,en;q=0.9,en-US;q=0.8",
        "sec_ch_ua": '"Chromium";v="116", "Not)A;Brand";v="24", "Google Chrome";v="116"',
        "sec_ch_ua_mobile": "?0",
        "sec_ch_ua_platform": '"Linux"',
    },
    {
        "impersonate": "edge101",
        "user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/101.0.4951.64 Safari/537.36 Edg/101.0.1210.53"
        ),
        "accept_language": "en-US,en;q=0.9",
        "sec_ch_ua": '" Not A;Brand";v="99", "Chromium";v="101", "Microsoft Edge";v="101"',
        "sec_ch_ua_mobile": "?0",
        "sec_ch_ua_platform": '"Windows"',
    },
    {
        "impersonate": "safari17_0",
        "user_agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) "
            "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
        ),
        "accept_language": "en-US,en;q=0.9",
        "sec_ch_ua": None,
        "sec_ch_ua_mobile": None,
        "sec_ch_ua_platform": None,
    },
    {
        "impersonate": "chrome131",
        "user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "accept_language": "en-US,en;q=0.9",
        "sec_ch_ua": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
        "sec_ch_ua_mobile": "?0",
        "sec_ch_ua_platform": '"Windows"',
    },
    {
        "impersonate": "safari18_0",
        "user_agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 15_0) "
            "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"
        ),
        "accept_language": "en-GB,en;q=0.9",
        "sec_ch_ua": None,
        "sec_ch_ua_mobile": None,
        "sec_ch_ua_platform": None,
    },
]


def get_fingerprint_profile(worker_id: int = 0, attempt: int = 1) -> dict:
    """Deterministically selects a browser TLS/JA3 & header profile by worker_id and attempt."""
    if not FINGERPRINT_PROFILES:
        return {
            "impersonate": DEFAULT_IMPERSONATE,
            "user_agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
            "accept_language": "en-US,en;q=0.9",
            "sec_ch_ua": '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
            "sec_ch_ua_mobile": "?0",
            "sec_ch_ua_platform": '"Windows"',
        }
    idx = (abs(int(worker_id)) + max(0, int(attempt) - 1)) % len(FINGERPRINT_PROFILES)
    return FINGERPRINT_PROFILES[idx]


def _build_request_headers(profile: dict) -> dict:
    """Constructs request headers matching the chosen browser fingerprint profile."""
    headers = {
        "Accept": "*/*",
        "Accept-Language": profile.get("accept_language", "en-US,en;q=0.9"),
        "Referer": "https://www.google.com/maps",
        "User-Agent": profile["user_agent"],
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
        "X-Requested-With": "XMLHttpRequest",
    }
    if profile.get("sec_ch_ua"):
        headers["Sec-Ch-Ua"] = profile["sec_ch_ua"]
        headers["Sec-Ch-Ua-Mobile"] = profile.get("sec_ch_ua_mobile", "?0")
        headers["Sec-Ch-Ua-Platform"] = profile.get("sec_ch_ua_platform", '"Windows"')
    return headers


def _emit_job_proxy_event(
    job_id: Optional[str],
    endpoint: Optional[Any],
    proxy_label: str,
    ok: bool,
    blocked: bool,
    reason: Optional[str] = None,
) -> None:
    if not job_id:
        return
    try:
        record_job_proxy_event(
            job_id,
            endpoint.id if endpoint else "direct",
            proxy_label,
            mode="proxy" if endpoint else "direct",
            ok=ok,
            blocked=blocked,
            reason=reason,
        )
    except Exception:
        pass


def build_pb_parameter(lat: float, lon: float, offset: int = 0, radius: float = 3500.0) -> str:
    """
    CRITICAL GEO RULE:
    !1d = Radius in meters (float)
    !2d = LONGITUDE (must be LON first!)
    !3d = LATITUDE (must be LAT second!)
    !7i20 = Results per page (20)
    !8i{offset} = Pagination offset (0, 20, 40, 60...)
    """
    return (
        f"!4m8!1m3!1d{radius}!2d{lon}!3d{lat}"
        f"!3m2!1i1024!2i768!4f13.1"
        f"!7i20!8i{offset}"
        f"!10b1!12m8!1m1!18b1!2m3!5m1!6e2!20e3!10b1!16b1"
    )


def _wait_or_stop(seconds: float, stop_event: Optional[Any]) -> bool:
    """Interruptible sleep. Returns True when the caller should cancel."""
    if stop_event and stop_event.is_set():
        return True
    if stop_event:
        return bool(stop_event.wait(timeout=seconds))
    time.sleep(seconds)
    return False


def build_search_url(
    keyword: str,
    area_name: str,
    lat: float,
    lon: float,
    offset: int = 0,
    radius: float = 3500.0,
    gl: str = "bd",
    hl: str = "en",
) -> str:
    """Constructs the internal Google Maps search endpoint URL."""
    full_query = f"{keyword} in {area_name}"
    encoded_q = quote(full_query)
    pb = build_pb_parameter(lat=lat, lon=lon, offset=offset, radius=radius)
    return f"https://www.google.com/search?tbm=map&authuser=0&hl={hl}&gl={gl}&q={encoded_q}&pb={pb}"


def fetch_single_page(
    keyword: str,
    area_name: str,
    lat: float,
    lon: float,
    offset: int = 0,
    radius: float = 3500.0,
    gl: str = "bd",
    hl: str = "en",
    retries: int = 3,
    stop_event: Optional[Any] = None,
    job_id: Optional[str] = None,
    worker_id: int = 0,
) -> Optional[str]:
    """
    Fetches raw response text for a single offset page of Google Maps reverse API.
    Uses curl_cffi with per-worker TLS/JA3 & header fingerprint rotation and
    load-balanced proxy acquisition/release with health & latency tracking.
    A 429/403/503 or proxy network error immediately quarantines that proxy
    and excludes it from subsequent retries in the same call.
    Supports instant cancellation via stop_event.
    """
    if stop_event and stop_event.is_set():
        return None

    url = build_search_url(
        keyword=keyword,
        area_name=area_name,
        lat=lat,
        lon=lon,
        offset=offset,
        radius=radius,
        gl=gl,
        hl=hl,
    )

    manager = get_proxy_manager()
    excluded_ids = set()

    for attempt in range(1, max(1, retries) + 1):
        if stop_event and stop_event.is_set():
            return None

        profile = get_fingerprint_profile(worker_id=worker_id, attempt=attempt)
        headers = _build_request_headers(profile)
        impersonate_target = profile.get("impersonate") or DEFAULT_IMPERSONATE

        endpoint = manager.acquire(excluded_ids=excluded_ids)
        proxy_kwargs = endpoint.curl_kwargs() if endpoint else {}
        proxy_label = endpoint.label if endpoint else "direct"
        if endpoint:
            print(
                f"[Proxy] Worker {worker_id} attempt {attempt}/{retries} via {proxy_label} ({impersonate_target})",
                flush=True,
            )

        wait_time = 0.0
        should_retry = False
        started = time.monotonic()

        try:
            try:
                response = requests.get(
                    url,
                    impersonate=impersonate_target,
                    headers=headers,
                    timeout=DEFAULT_TIMEOUT,
                    **proxy_kwargs,
                )
            except Exception as exc:
                redacted = redact_proxy_text(exc)
                manager.mark_failed(endpoint, f"network/timeout error: {redacted}", http_status=None)
                if endpoint is not None:
                    excluded_ids.add(endpoint.id)
                _emit_job_proxy_event(
                    job_id,
                    endpoint,
                    proxy_label,
                    ok=False,
                    blocked=False,
                    reason=f"network/timeout error: {redacted}"[:140],
                )
                wait_time = 0.4 + (0.2 * attempt) + random.uniform(0.0, 0.3)
                print(
                    f"[Error] Worker {worker_id} network exception on attempt {attempt}/{retries} via {proxy_label}: "
                    f"{redacted}. Rotating proxy in {wait_time:.1f}s...",
                    flush=True,
                )
                should_retry = True
            else:
                latency_ms = (time.monotonic() - started) * 1000.0
                status = getattr(response, "status_code", None)
                if status == 200:
                    manager.mark_success(endpoint, latency_ms=latency_ms)
                    _emit_job_proxy_event(
                        job_id,
                        endpoint,
                        proxy_label,
                        ok=True,
                        blocked=False,
                        reason=None,
                    )
                    return response.text

                if status in (429, 403, 503):
                    manager.mark_failed(endpoint, f"HTTP {status}", http_status=status)
                    if endpoint is not None:
                        excluded_ids.add(endpoint.id)
                    _emit_job_proxy_event(
                        job_id,
                        endpoint,
                        proxy_label,
                        ok=False,
                        blocked=True,
                        reason=f"HTTP {status}",
                    )
                    wait_time = (0.5 if status == 429 else 1.0) + random.uniform(0.0, 0.4)
                    print(
                        f"[RateLimit/Server] Worker {worker_id} HTTP {status} on attempt {attempt}/{retries} "
                        f"via {proxy_label}. Rotating proxy in {wait_time:.1f}s...",
                        flush=True,
                    )
                else:
                    _emit_job_proxy_event(
                        job_id,
                        endpoint,
                        proxy_label,
                        ok=False,
                        blocked=False,
                        reason=f"HTTP {status}",
                    )
                    wait_time = 0.8 + random.uniform(0.0, 0.5)
                    print(
                        f"[Warning] Worker {worker_id} HTTP {status} on attempt {attempt}/{retries} "
                        f"via {proxy_label} for offset {offset}",
                        flush=True,
                    )
                should_retry = True
        finally:
            manager.release(endpoint)

        if should_retry and _wait_or_stop(wait_time, stop_event):
            return None

    return None


fetch_gmaps_page = fetch_single_page


def fetch_all_pages_for_location(
    keyword: str,
    area_name: str,
    lat: float,
    lon: float,
    radius: float = 3500.0,
    max_pages: int = DEFAULT_MAX_PAGES_PER_SEARCH,
    gl: str = "bd",
    hl: str = "en",
    stop_event: Optional[Any] = None,
    on_page_leads: Optional[Callable[[List[LeadItem]], None]] = None,
    job_id: Optional[str] = None,
    worker_id: int = 0,
) -> List[LeadItem]:
    """
    Simulates Google Maps sidebar scrolling by incrementing !8i{offset} by 20.
    Fetches up to 120 leads per sub-location with intelligent early-stopping,
    cancellation check via stop_event, and real-time on_page_leads callback.
    """
    all_leads: List[LeadItem] = []
    seen_place_ids_in_session = set()
    source_query = f"{keyword} in {area_name}"

    for page_idx in range(max_pages):
        # Cancellation check before fetching
        if stop_event and stop_event.is_set():
            break

        offset = page_idx * 20  # 0, 20, 40, 60, 80, 100

        raw_json_text = fetch_single_page(
            keyword=keyword,
            area_name=area_name,
            lat=lat,
            lon=lon,
            offset=offset,
            radius=radius,
            gl=gl,
            hl=hl,
            stop_event=stop_event,
            job_id=job_id,
            worker_id=worker_id,
        )

        if not raw_json_text:
            break

        if stop_event and stop_event.is_set():
            break

        page_leads = parse_gmaps_leads(raw_json_text, source_query=source_query, country_code=gl)

        # Stop Condition 1: No more results found
        if not page_leads:
            break

        # Check for new unique leads in this page
        new_leads_in_page: List[LeadItem] = []
        for lead in page_leads:
            pid = lead.place_id
            if pid and pid not in seen_place_ids_in_session:
                seen_place_ids_in_session.add(pid)
                all_leads.append(lead)
                new_leads_in_page.append(lead)

        # Stop Condition 2: Google started repeating the same results
        if not new_leads_in_page:
            break

        # Real-time page callback
        if on_page_leads and new_leads_in_page:
            on_page_leads(new_leads_in_page)

        # Stop Condition 3: Less than 15 results returned means end of list
        if len(page_leads) < 15:
            break

        if stop_event and stop_event.is_set():
            break

        # Polite human-like jitter delay between pages (interruptible on stop)
        jitter_delay = random.uniform(0.8, 2.0)
        if stop_event:
            if stop_event.wait(timeout=jitter_delay):
                break
        else:
            time.sleep(jitter_delay)

    return all_leads


search_gmaps_sublocation = fetch_all_pages_for_location
