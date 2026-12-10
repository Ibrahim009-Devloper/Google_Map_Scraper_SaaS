"""
Master Orchestration Pipeline for Google Maps Lead Generation Agent.
Coordinates planning, geo-split scraping, global deduplication, filtering,
conditional website enrichment, and export to JSON & CSV.
"""

import os
import sys
import csv
import json
import math
import time
import datetime
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Dict, Any, Optional, Callable

# Ensure Windows stdout never crashes on international characters
if sys.platform.startswith("win"):
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if sys.stderr and hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def safe_print(*args, **kwargs):
    """Safely prints to stdout without raising UnicodeEncodeError on Windows."""
    try:
        print(*args, **kwargs)
    except Exception:
        try:
            sanitized = [str(a).encode("ascii", errors="replace").decode("ascii") for a in args]
            print(*sanitized, **kwargs)
        except Exception:
            pass

from config import LEADS_DIR, ANONYMOUS_LEAD_LIMIT
from proxy_manager import get_proxy_manager
from agent.schemas import ActionPlan, LeadItem, SubLocation
from agent.cleaner import clean_lead_item
from agent.gmaps_client import search_gmaps_sublocation
from agent.web_enricher import enrich_leads_concurrently
from backend.temp_store import (
    init_db_sync,
    create_job_sync,
    update_job_sync,
    get_job_sync,
    add_job_log_sync,
    save_temp_leads_batch_sync,
    delete_temp_lead_sync,
    get_temp_leads_sync,
    increment_anonymous_quota_sync,
    get_anonymous_quota_sync,
)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Computes great-circle distance in kilometers between two lat/lon coordinates."""
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (
        math.sin(d_lat / 2.0) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * (math.sin(d_lon / 2.0) ** 2)
    )
    return 6371.0 * 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


_ACTIVE_PIPELINES_LOCK = threading.Lock()
_ACTIVE_PIPELINES = 0


def _adaptive_worker_budget(concurrent_jobs: int) -> int:
    """Scales per-job workers smoothly so 1-2 users get full speed and 10-15 users don't thrash 3 OCPU."""
    if concurrent_jobs <= 2:
        return 10
    if concurrent_jobs <= 6:
        return 6
    return 4


def is_lead_category_relevant(lead_category: Optional[str], target_keywords: List[str], user_prompt: Optional[str] = None) -> bool:
    """
    Checks if a lead's business category is relevant to the target search keywords.
    Prevents irrelevant Google Maps results (e.g. gas stations, banks when searching for dentists/plumbers).
    """
    if not lead_category or not lead_category.strip():
        return True
    if not target_keywords:
        return True

    try:
        from backend.seo_audit.analyzer import matches_category_synonyms
    except Exception:
        def matches_category_synonyms(category, text):
            if not category or not text:
                return False
            c = str(category).strip().lower()
            t = str(text).lower()
            if c in t or t in c:
                return True
            for w in c.split():
                if len(w) >= 3 and w in t:
                    return True
            return False

    target_terms = list(target_keywords)
    if user_prompt:
        target_terms.append(user_prompt)

    cat_low = lead_category.strip().lower()
    cat_words = [w for w in re.split(r"[^a-z0-9]+", cat_low) if len(w) >= 4]
    from difflib import SequenceMatcher

    for kw in target_terms:
        kw_low = kw.strip().lower()
        if matches_category_synonyms(kw_low, cat_low) or matches_category_synonyms(cat_low, kw_low):
            return True
        if kw_low in cat_low or cat_low in kw_low:
            return True
        kw_words = [w for w in re.split(r"[^a-z0-9]+", kw_low) if len(w) >= 4]
        for cw in cat_words:
            for kww in kw_words:
                if SequenceMatcher(None, cw, kww).ratio() >= 0.72:
                    return True

    return False


def is_non_business_pin(lead: LeadItem) -> bool:
    """
    Identifies non-business pins (e.g. neighborhood landmarks, administrative pins, gov/edu).
    Returns True if the pin should be dropped/skipped:
    - NO category AND reviews_count == 0 AND no phone
    - Website domain ends with .gov or .edu
    """
    has_no_category = not (lead.category and lead.category.strip())
    has_zero_reviews = (lead.reviews_count or 0) == 0
    has_no_phone = not (lead.phone and str(lead.phone).strip())
    if has_no_category and has_zero_reviews and has_no_phone:
        return True

    if lead.website_url:
        try:
            from urllib.parse import urlsplit
            dom = urlsplit(lead.website_url).netloc.lower().split(":")[0].strip()
            if dom.startswith("www."):
                dom = dom[4:]
            if dom.endswith(".gov") or dom.endswith(".edu") or ".gov." in dom or ".edu." in dom:
                return True
        except Exception:
            pass

    return False


def filter_lead(
    lead: LeadItem,
    plan: ActionPlan,
    anchor_locations: Optional[List[SubLocation]] = None,
    allow_unverified_no_website: bool = False,
) -> bool:
    """
    Applies criteria from plan.filters to a parsed LeadItem.
    Returns True if lead passes all criteria, False otherwise.
    """
    # 0. Non-Business Pin & Gov/Edu Filter
    if is_non_business_pin(lead):
        return False

    # 0b. Strict Geographic Boundary Check (never select leads outside the user's requested city/area)
    anchors = anchor_locations if anchor_locations else (plan.sub_locations or [])
    if anchors and lead.lat is not None and lead.lon is not None:
        from agent.planner import haversine_km

        c_lat = sum(s.lat for s in anchors) / len(anchors)
        c_lon = sum(s.lon for s in anchors) / len(anchors)
        spread_km = max(haversine_km(c_lat, c_lon, s.lat, s.lon) for s in anchors)
        if spread_km <= 60.0:
            prompt_low = (plan.user_prompt or "").lower()
            is_subcity = bool(
                re.search(r"\b(?:east|west|north|south|central|downtown|midtown)\b", prompt_low)
            ) or spread_km <= 20.0
            max_dist_km = 18.0 if is_subcity else 30.0
            min_dist = min(haversine_km(lead.lat, lead.lon, s.lat, s.lon) for s in anchors)
            if min_dist > max_dist_km:
                return False

    filters = plan.filters

    # 0c. Drop completely contact-less rows unless user explicitly requested no_website
    if filters.website_requirement != "no_website":
        if not lead.phone and not lead.website_url and not lead.emails:
            return False

    # 1. Website Requirement Filter
    if filters.website_requirement == "no_website":
        if lead.website_status not in ("No Website", "Social Link Only"):
            return False
    elif filters.website_requirement == "has_real_website":
        if lead.website_status != "Has Own Website":
            if not (allow_unverified_no_website and lead.website_status == "No Website"):
                return False

    # 2. Phone Requirement Filter
    if filters.must_have_phone:
        if not lead.phone or not str(lead.phone).strip():
            return False

    # 3. Rating Filter (Minimum & Maximum)
    has_rating_filter = (filters.min_rating > 0.0) or (filters.max_rating is not None)
    if has_rating_filter:
        if lead.rating is None:
            return False
        if filters.min_rating > 0.0 and lead.rating < filters.min_rating:
            return False
        if filters.max_rating is not None and lead.rating > filters.max_rating:
            return False

    # 4. Reviews Filter (Minimum & Maximum)
    if filters.min_reviews > 0:
        if lead.reviews_count < filters.min_reviews:
            return False
    if filters.max_reviews is not None:
        if lead.reviews_count > filters.max_reviews:
            return False

    # 5. Universal Non-Business Junk Category Blocklist (replaces brittle keyword allowlist
    # so any niche like "electrolyte gummy business" passes without needing manual category rules)
    if lead.category:
        cat_low = lead.category.strip().lower()
        prompt_low = (plan.user_prompt or "").lower()
        junk_cats = {
            "atm", "bus stop", "bus station", "train station", "subway station",
            "metro station", "parking lot", "parking garage", "public bathroom",
            "public restroom", "post box", "mailbox", "cemetery", "landmark",
        }
        if cat_low in junk_cats and cat_low not in prompt_low:
            return False

        # For trade/service searches (e.g. plumbers, electricians, roofers), exclude retail supply
        # stores and unrelated appliance repair shops unless the user explicitly asked for them.
        service_trade_words = ("plumber", "plumbing", "electrician", "roofer", "roofing", "hvac", "locksmith", "carpenter", "painter")
        retail_opt_in_words = ("store", "supply", "supplies", "shop", "wholesale", "merchant", "hardware", "appliance", "parts")
        if any(w in prompt_low for w in service_trade_words) and not any(w in prompt_low for w in retail_opt_in_words):
            excluded_supply_cats = {
                "plumbing supply store", "plumbers' merchant", "plumbers merchant",
                "builders' merchant", "builders merchant",
                "electrical supply store", "roofing supply store",
                "hardware store", "home improvement store", "building materials store",
                "appliance repair service", "appliance store", "department store",
            }
            if cat_low in excluded_supply_cats:
                return False

        # In sparse/small towns (e.g. Nome, Alaska), Google Maps falls back to unrelated local
        # staples (grocery, auto repair, lodge, snowmobile dealer). Drop them unless asked for.
        sparse_fallback_cats = {
            "grocery store", "supermarket", "convenience store", "gas station",
            "auto repair shop", "car repair and maintenance service",
            "lodge", "hotel", "motel", "bed & breakfast", "inn",
            "snowmobile dealer", "port operating company", "ferry service",
            "apartment building", "apartment complex",
        }
        if cat_low in sparse_fallback_cats:
            cat_tokens = [t for t in re.split(r"[^a-z]+", cat_low) if len(t) >= 3]
            if not any(t in prompt_low for t in cat_tokens):
                return False

    # Specific uncommon niche nouns (e.g. llama, yacht, helicopter) must appear in name/category/website
    specific_niche_nouns = (
        "llama", "alpaca", "yacht", "sailboat", "helicopter", "ostrich",
        "falcon", "peacock", "camel", "reptile", "ferret",
    )
    prompt_low_full = (plan.user_prompt or "").lower()
    matched_nouns = [n for n in specific_niche_nouns if re.search(rf"\b{n}s?\b", prompt_low_full)]
    if matched_nouns:
        haystack = f"{lead.name or ''} {lead.category or ''} {lead.website_url or ''}".lower()
        if not any(n in haystack for n in matched_nouns):
            return False

    return True


def export_leads_to_json(leads: List[LeadItem], filepath: str) -> None:
    """Exports leads list to formatted JSON file iteratively without RAM bloat."""
    with open(filepath, "w", encoding="utf-8") as f:
        f.write("[\n")
        total = len(leads)
        for i, lead in enumerate(leads):
            lead_json = json.dumps(lead.model_dump(), ensure_ascii=False)
            if i < total - 1:
                f.write(f"  {lead_json},\n")
            else:
                f.write(f"  {lead_json}\n")
        f.write("]\n")


_CLEAN_INTL_PHONE_RE = re.compile(r"^\+\d[\d\s().-]+$")


def _csv_safe(value: Any) -> Any:
    """
    Fix #8 / N11: neutralize CSV/Excel formula injection. If a cell begins with
    =, +, -, @, Tab or CR, Excel/Sheets may evaluate it as a formula. Prefix
    such values with a single quote so they are treated as plain text, while
    leaving clean international phone numbers (+1 (713) 555-1234) unprefixed.
    """
    if isinstance(value, str) and value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        if value[0] == "+" and _CLEAN_INTL_PHONE_RE.match(value):
            return value
        return "'" + value
    return value


def export_leads_to_csv(leads: List[LeadItem], filepath: str) -> None:
    """
    Exports leads list to UTF-8-SIG CSV file for direct opening in Excel/Google Sheets.
    Flattens nested social links and emails into clean semicolon/comma separated strings.
    """
    fieldnames = [
        "place_id",
        "name",
        "category",
        "phone",
        "website_status",
        "website_url",
        "facebook",
        "instagram",
        "linkedin",
        "whatsapp",
        "emails",
        "cms_tech",
        "rating",
        "reviews_count",
        "price_range",
        "is_unclaimed_business",
        "neighborhood",
        "address",
        "latitude",
        "longitude",
        "order_link",
        "google_maps_url",
        "source_query",
    ]

    include_seo = any(bool(getattr(l, "seo_report", None)) for l in leads)
    if include_seo:
        fieldnames.extend(["seo_health_score", "lead_pitch_priority", "icebreaker_hook"])

    include_intel = any(bool(getattr(l, "website_intel", None)) for l in leads)
    if include_intel:
        fieldnames.extend([
            "website_intel_status",
            "website_type",
            "website_type_confidence",
            "platform",
            "signals",
            "evidence",
            "website_intel_checked_at",
        ])

    with open(filepath, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for lead in leads:
            row = {
                "place_id": lead.place_id,
                "name": lead.name,
                "category": lead.category or "",
                "phone": lead.phone or "",
                "website_status": lead.website_status,
                "website_url": lead.website_url or "",
                "facebook": lead.social_links.facebook or "",
                "instagram": lead.social_links.instagram or "",
                "linkedin": lead.social_links.linkedin or "",
                "whatsapp": lead.social_links.whatsapp or "",
                "emails": "; ".join(lead.emails) if lead.emails else "",
                "cms_tech": lead.cms_tech or "",
                "rating": lead.rating if lead.rating is not None else "",
                "reviews_count": lead.reviews_count,
                "price_range": lead.price_range or "",
                "is_unclaimed_business": "Yes" if lead.is_unclaimed_business else "No",
                "neighborhood": lead.neighborhood or "",
                "address": lead.address or "",
                "latitude": lead.lat if lead.lat is not None else "",
                "longitude": lead.lon if lead.lon is not None else "",
                "order_link": lead.order_link or "",
                "google_maps_url": lead.google_maps_url or "",
                "source_query": lead.source_query or "",
            }
            if include_seo:
                sr = lead.seo_report if isinstance(lead.seo_report, dict) else {}
                xlsx_d = sr.get("xlsx_row_data") or {}
                score_val = xlsx_d.get("SEO Health Score")
                if score_val is None and sr.get("seo_health_score") is not None:
                    score_val = f"{sr.get('seo_health_score')}/100"
                row.update({
                    "seo_health_score": score_val if score_val is not None else "",
                    "lead_pitch_priority": sr.get("lead_pitch_priority") or "",
                    "icebreaker_hook": sr.get("icebreaker_hook") or "",
                })
            if include_intel:
                wi = lead.website_intel if isinstance(lead.website_intel, dict) else {}
                sigs = wi.get("signals") or {}
                active_sigs = [k for k, v in sigs.items() if v is True] if isinstance(sigs, dict) else []
                ev = wi.get("evidence") or []
                row.update({
                    "website_intel_status": wi.get("status") or "",
                    "website_type": wi.get("website_type") or "",
                    "website_type_confidence": wi.get("website_type_confidence") if wi.get("website_type_confidence") is not None else "",
                    "platform": wi.get("platform") or "",
                    "signals": "; ".join(active_sigs[:10]),
                    "evidence": "; ".join(str(x) for x in ev[:5]) if isinstance(ev, list) else str(ev),
                    "website_intel_checked_at": wi.get("website_intel_checked_at") or "",
                })
            # Fix #8: sanitize every cell before it reaches the CSV writer.
            row = {key: _csv_safe(val) for key, val in row.items()}
            writer.writerow(row)


def normalize_phone_key(phone: Optional[str]) -> Optional[str]:
    """Extracts normalized digit key for phone deduplication."""
    if not phone:
        return None
    digits = re.sub(r'\D', '', str(phone))
    if len(digits) < 7:
        return None
    return digits[-10:] if len(digits) >= 10 else digits


def normalize_email_key(email: Optional[str]) -> Optional[str]:
    """Extracts normalized lower-case email key for deduplication."""
    if not email:
        return None
    e = str(email).strip().lower()
    return e if "@" in e else None


def _run_pipeline_impl(
    plan: ActionPlan,
    job_id: Optional[str] = None,
    session_owner: Optional[str] = None,
    is_authenticated: bool = False,
    stop_event: Optional[Any] = None,
    on_progress: Optional[Callable[[int, int, str, int], None]] = None,
    on_batch: Optional[Callable[[str, List[LeadItem]], None]] = None,
    max_leads_limit: Optional[int] = None,
    export_files: bool = True,
    concurrent_jobs: int = 1,
) -> Dict[str, Any]:
    """
    Executes end-to-end lead generation pipeline:
    1. Quota verification (1,000 leads for anonymous users)
    2. Local SQLite WAL temp buffer initialization & real-time caching
    3. Geo-split scraping across all keywords and sub-locations
    4. Global deduplication by place_id & live user criteria filtering
    5. Real-time batch callbacks & stop_event responsiveness (zero data loss)
    6. Conditional deep website enrichment
    7. Export to JSON and CSV
    """
    init_db_sync()

    if stop_event is None:
        stop_event = threading.Event()

    if not plan.sub_locations or len(plan.sub_locations) == 0:
        from agent.planner import get_default_sub_locations
        plan.sub_locations = get_default_sub_locations(plan.country_code or "bd")

    # Target limit & Anonymous user quota enforcement
    effective_limit = max_leads_limit
    if plan.target_leads and plan.target_leads > 0:
        if effective_limit is None or plan.target_leads < effective_limit:
            effective_limit = plan.target_leads

    if not is_authenticated:
        if effective_limit is None or effective_limit > ANONYMOUS_LEAD_LIMIT:
            effective_limit = ANONYMOUS_LEAD_LIMIT

    anchor_locations = list(plan.sub_locations)

    # For large target goals, ensure full 6-page scrolling (120 leads/query) and multi-location expansion
    if effective_limit and effective_limit > 100:
        plan.filters.max_pages_per_search = 6
        from agent.planner import expand_sub_locations_for_target
        plan.sub_locations = expand_sub_locations_for_target(
            base_sub_locations=plan.sub_locations,
            target_leads=effective_limit,
            keywords=plan.keywords,
            country_code=plan.country_code or "bd",
            anchor_locations=anchor_locations,
        )

    if session_owner and not is_authenticated:
        existing_scraped = get_anonymous_quota_sync(session_owner)
        if existing_scraped >= ANONYMOUS_LEAD_LIMIT:
            print(f"[Quota] Identifier {session_owner} reached anonymous limit ({existing_scraped}/{ANONYMOUS_LEAD_LIMIT}). Login required.")
            if job_id:
                existing_job = get_job_sync(job_id)
                if not existing_job:
                    create_job_sync(
                        job_id=job_id,
                        session_owner=session_owner,
                        is_authenticated=False,
                        prompt=plan.user_prompt or "",
                    )
                update_job_sync(job_id, status="limit_reached", current_area=f"{ANONYMOUS_LEAD_LIMIT:,} Lead Quota Reached. Login required.")
            return {
                "job_id": job_id,
                "status": "limit_reached",
                "total_raw": 0,
                "total_filtered": 0,
                "json_path": None,
                "csv_path": None,
                "leads": [],
            }

    # Initialize job in SQLite if job_id provided
    if job_id:
        existing_job = get_job_sync(job_id)
        if not existing_job:
            create_job_sync(
                job_id=job_id,
                session_owner=session_owner or f"anon_{job_id[:8]}",
                is_authenticated=is_authenticated,
                prompt=plan.user_prompt or "",
            )
        else:
            update_job_sync(job_id, status="running", current_area="Initializing AI Planner...")

    all_raw_leads: List[LeadItem] = []
    filtered_leads: List[LeadItem] = []
    seen_place_ids: set = set()
    seen_root_domains: set = set()
    phone_to_lead_idx: Dict[str, int] = {}
    email_to_lead_idx: Dict[str, int] = {}
    job_status = "running"
    start_time = time.time()
    state_lock = threading.RLock()
    claimed_location_lock = threading.Lock()
    claimed_location_keys: set = set()

    def try_claim_location_task(sub_loc: Any, keyword: str) -> bool:
        """Atomically claims a (area_name, lat, lon, keyword) task so no pair is ever scraped twice."""
        key = (
            str(getattr(sub_loc, "area_name", "") or "").strip().lower(),
            round(float(sub_loc.lat), 4),
            round(float(sub_loc.lon), 4),
            str(keyword or "").strip().lower(),
        )
        with claimed_location_lock:
            if key in claimed_location_keys:
                return False
            claimed_location_keys.add(key)
            return True

    def pipeline_log(msg: str, level: str = "INFO") -> None:
        print(msg, flush=True)
        if job_id:
            try:
                add_job_log_sync(job_id, msg, level=level)
            except Exception:
                pass

    desired = _adaptive_worker_budget(concurrent_jobs)
    exec_plan = get_proxy_manager().get_execution_plan(desired_workers=desired)
    max_subloc_workers = max(1, int(exec_plan.get("active_workers", 3)))
    exec_mode = exec_plan.get("mode", "direct")
    usable_proxies = exec_plan.get("healthy_proxies", 0)
    enrich_workers = max(max_subloc_workers, 6) if concurrent_jobs <= 2 else (5 if concurrent_jobs <= 6 else 3)

    initial_tasks: List[tuple] = []
    for sub_loc in plan.sub_locations:
        for keyword in plan.keywords:
            if try_claim_location_task(sub_loc, keyword):
                initial_tasks.append((sub_loc, keyword))

    total_tasks = len(initial_tasks)
    completed_tasks = 0

    pipeline_log(
        f"[Pipeline] Starting parallel scrape (mode={exec_mode}, workers={max_subloc_workers}, "
        f"usable_proxies={usable_proxies}) for {len(plan.sub_locations)} sub-locations and "
        f"{len(plan.keywords)} keywords ({total_tasks} unique searches). Target: {effective_limit or 'Unlimited'} leads.",
        "INFO",
    )

    pending_db_leads: List[LeadItem] = []
    quota_credited = 0

    intel_plan = getattr(plan, "website_intelligence", None)
    intel_enabled = bool(intel_plan and intel_plan.enabled)
    matched_count = 0
    bonus_count = 0
    bonus_cap = max(50, 2 * (effective_limit or 50))

    def _is_bonus_lead(lead_obj: LeadItem) -> bool:
        if not intel_enabled:
            return False
        wi = lead_obj.website_intel if isinstance(lead_obj.website_intel, dict) else {}
        return wi.get("status") == "uncertain"

    def _target_progress_count() -> int:
        return matched_count if intel_enabled else len(filtered_leads)

    def flush_pending_db_leads() -> None:
        nonlocal pending_db_leads, quota_credited
        with state_lock:
            if not pending_db_leads or not job_id:
                return
            batch_to_save = pending_db_leads
            pending_db_leads = []
            quota_basis = _target_progress_count()
            leads_count_snapshot = quota_basis if intel_enabled else len(filtered_leads)
            target_cap = effective_limit if effective_limit else quota_basis
            credited_target = min(quota_basis, target_cap)
            quota_delta = max(0, credited_target - quota_credited)
            quota_credited += quota_delta
        # Perform SQLite I/O outside state_lock so parallel workers never block each other
        save_temp_leads_batch_sync(job_id, batch_to_save, quota_increment=quota_delta)
        update_job_sync(job_id, leads_count=leads_count_snapshot)
        if session_owner and not is_authenticated and quota_delta > 0:
            increment_anonymous_quota_sync(session_owner, quota_delta)

    # Helper: Clean, filter, commit in batches to SQLite, and stream live to user
    def save_and_stream_lead(lead: LeadItem) -> bool:
        nonlocal filtered_leads, job_status, matched_count, bonus_count

        if stop_event and stop_event.is_set():
            with state_lock:
                if job_status == "running":
                    job_status = "stopped"
                flush_pending_db_leads()
            return False

        # Website Intelligence gate: return ONLY verified matched leads (drop uncertain/unknown/no_match)
        if intel_enabled:
            wi_dict = lead.website_intel if isinstance(lead.website_intel, dict) else {}
            if wi_dict.get("status") != "matched":
                return False

        # Professional formatting and cleaning pass on lead
        cleaned_lead = clean_lead_item(lead, country_code=plan.country_code)

        # Must Have Email Filter: If enabled, skip leads without verified emails
        if plan.filters.must_have_email and not _is_bonus_lead(cleaned_lead):
            if not cleaned_lead.emails:
                print(f"    -> [Filter Skip: No Email] '{cleaned_lead.name}' has no verified public email. Continuing search...", flush=True)
                return False

        # Weak Website / Max SEO Score Filter: Keep only websites whose measured SEO score is <= max_seo_score
        if plan.filters.max_seo_score is not None:
            seo_obj = cleaned_lead.seo_report if isinstance(cleaned_lead.seo_report, dict) else None
            seo_score = seo_obj.get("seo_health_score") if seo_obj else None
            if seo_score is None or seo_score > plan.filters.max_seo_score:
                print(f"    -> [Filter Skip: SEO Score {seo_score}] '{cleaned_lead.name}' exceeds weak-website threshold ({plan.filters.max_seo_score}).", flush=True)
                return False

        p_key = normalize_phone_key(cleaned_lead.phone)
        e_keys = [normalize_email_key(em) for em in cleaned_lead.emails if normalize_email_key(em)]
        is_bonus = _is_bonus_lead(cleaned_lead)

        batch_callback_lead: Optional[LeadItem] = None
        result_flag = True

        with state_lock:
            if stop_event and stop_event.is_set():
                if job_status == "running":
                    job_status = "stopped"
                flush_pending_db_leads()
                return False

            # Strictly enforce target leads limit (only matched leads count when Website Intel is active)
            if effective_limit and _target_progress_count() >= effective_limit:
                if plan.target_leads and _target_progress_count() >= plan.target_leads and effective_limit == plan.target_leads:
                    job_status = "completed"
                else:
                    job_status = "limit_reached"
                flush_pending_db_leads()
                if stop_event and hasattr(stop_event, "set"):
                    stop_event.set()
                return False

            if is_bonus and bonus_count >= bonus_cap:
                return False

            # Multi-Key Deduplication: normalized phone and email checks
            matched_idx = None
            dup_field = ""

            if p_key and p_key in phone_to_lead_idx:
                matched_idx = phone_to_lead_idx[p_key]
                dup_field = f"phone '{cleaned_lead.phone}'"
            elif e_keys:
                for ek in e_keys:
                    if ek in email_to_lead_idx:
                        matched_idx = email_to_lead_idx[ek]
                        dup_field = f"email '{ek}'"
                        break

            if matched_idx is not None and matched_idx < len(filtered_leads):
                existing_lead = filtered_leads[matched_idx]
                existing_reviews = existing_lead.reviews_count or 0
                new_reviews = cleaned_lead.reviews_count or 0

                if new_reviews > existing_reviews:
                    # Upgraded listing with higher review count replaces earlier lower-review duplicate
                    print(
                        f"    -> [Deduplication Upgrade] Replacing '{existing_lead.name}' ({existing_reviews} reviews) with "
                        f"'{cleaned_lead.name}' ({new_reviews} reviews) sharing {dup_field}.",
                        flush=True,
                    )
                    if job_id and existing_lead.place_id != cleaned_lead.place_id:
                        pending_db_leads[:] = [
                            l for l in pending_db_leads if l.place_id != existing_lead.place_id
                        ]
                        try:
                            delete_temp_lead_sync(job_id, existing_lead.place_id)
                        except Exception:
                            pass

                    old_was_bonus = _is_bonus_lead(existing_lead)
                    if intel_enabled and old_was_bonus != is_bonus:
                        if is_bonus:
                            matched_count = max(0, matched_count - 1)
                            bonus_count += 1
                        else:
                            bonus_count = max(0, bonus_count - 1)
                            matched_count += 1

                    # Clear old mappings
                    old_p = normalize_phone_key(existing_lead.phone)
                    if old_p and old_p in phone_to_lead_idx:
                        del phone_to_lead_idx[old_p]
                    for old_e in existing_lead.emails:
                        old_ek = normalize_email_key(old_e)
                        if old_ek and old_ek in email_to_lead_idx:
                            del email_to_lead_idx[old_ek]

                    # Update in filtered_leads
                    filtered_leads[matched_idx] = cleaned_lead

                    # Register new mappings
                    if p_key:
                        phone_to_lead_idx[p_key] = matched_idx
                    for ek in e_keys:
                        email_to_lead_idx[ek] = matched_idx

                    if job_id:
                        pending_db_leads.append(cleaned_lead)
                        flush_pending_db_leads()
                        batch_callback_lead = cleaned_lead
                    if effective_limit and _target_progress_count() >= effective_limit:
                        flush_pending_db_leads()
                        if plan.target_leads and _target_progress_count() >= plan.target_leads and effective_limit == plan.target_leads:
                            job_status = "completed"
                        else:
                            job_status = "limit_reached"
                        if stop_event and hasattr(stop_event, "set"):
                            stop_event.set()
                        result_flag = False
                    else:
                        result_flag = True
                else:
                    # Existing listing has equal or more reviews: skip duplicate to protect outreach
                    print(
                        f"    -> [Filter Skip: Duplicate Contact] '{cleaned_lead.name}' ({new_reviews} reviews) shares {dup_field} "
                        f"with existing lead '{existing_lead.name}' ({existing_reviews} reviews). Skipping.",
                        flush=True,
                    )
                    return False
            else:
                # If not a duplicate, add to qualified list
                target_idx = len(filtered_leads)
                filtered_leads.append(cleaned_lead)
                if intel_enabled:
                    if is_bonus:
                        bonus_count += 1
                    else:
                        matched_count += 1
                if p_key:
                    phone_to_lead_idx[p_key] = target_idx
                for ek in e_keys:
                    email_to_lead_idx[ek] = target_idx

                # Instant real-time streaming: flush each lead immediately to SQLite so the UI displays it without delay
                if job_id:
                    pending_db_leads.append(cleaned_lead)
                    flush_pending_db_leads()
                    batch_callback_lead = cleaned_lead

                email_str = f" | Email: {cleaned_lead.emails[0]}" if cleaned_lead.emails else ""
                intel_tag = " [BONUS]" if is_bonus else (" [MATCHED]" if intel_enabled else "")
                safe_print(f"    [+1 Lead Harvested]{intel_tag} #{len(filtered_leads)} '{cleaned_lead.name}' ({cleaned_lead.website_status}){email_str}", flush=True)

                # Check quota limit or user requested target
                if effective_limit and _target_progress_count() >= effective_limit:
                    flush_pending_db_leads()
                    if plan.target_leads and _target_progress_count() >= plan.target_leads and effective_limit == plan.target_leads:
                        print(f"[Target] Achieved requested target ({_target_progress_count()}/{plan.target_leads} leads). Stopping dynamic loop.", flush=True)
                        job_status = "completed"
                    else:
                        print(f"[Quota] Reached lead limit ({_target_progress_count()}/{effective_limit}). Stopping early.", flush=True)
                        job_status = "limit_reached"
                    if stop_event and hasattr(stop_event, "set"):
                        stop_event.set()
                    result_flag = False
                else:
                    result_flag = True

        if job_id and batch_callback_lead is not None and on_batch:
            try:
                on_batch(job_id, [batch_callback_lead])
            except Exception as cb_err:
                print(f"[Warning] on_batch callback error: {cb_err}")

        return result_flag

    # Initialize Website Intelligence engine + non-blocking Layer-3 batch queue if enabled
    intel_engine = None
    intel_batch_queue = None
    if intel_enabled:
        from agent.website_intel.engine import WebsiteIntelEngine
        from agent.website_intel.batch_queue import Layer3BatchQueue
        from agent.website_intel.llm_router import FreeLLMRouter
        from agent.web_enricher import fetch_html as _fetch_subpage_html

        def _on_layer3_resolved(resolved_lead: LeadItem, _res: Any) -> None:
            if _res.status != "no_match":
                save_and_stream_lead(resolved_lead)

        intel_batch_queue = Layer3BatchQueue(
            router=FreeLLMRouter(),
            on_resolved=_on_layer3_resolved,
            batch_size=8,
            idle_flush_sec=3.0,
        )
        intel_engine = WebsiteIntelEngine(batch_queue=intel_batch_queue)

        def _website_intel_hook(lead_obj: LeadItem, html_home: Optional[str], headers_home: Dict[str, str]) -> str:
            return intel_engine.evaluate_lead(
                lead_obj,
                html_home,
                headers_home,
                intel_plan,
                subpage_fetcher=lambda sub_url: _fetch_subpage_html(sub_url, timeout=2.0),
            )
    else:
        _website_intel_hook = None

    # Page callback for real-time saving, filtering, and quota tracking
    def handle_page_leads(new_raw_leads: List[LeadItem], sub_loc: Optional[Any] = None):
        nonlocal all_raw_leads, filtered_leads, job_status

        batch_candidates: List[LeadItem] = []
        batch_default_city: Optional[str] = None

        with state_lock:
            if stop_event and stop_event.is_set():
                if job_status == "running":
                    job_status = "stopped"
                return

            if effective_limit and _target_progress_count() >= effective_limit:
                return

            for lead in new_raw_leads:
                if lead.place_id not in seen_place_ids:
                    seen_place_ids.add(lead.place_id)

                    # Geo-sanity guard: reject wrong-continent remote pins > 250 km from searched sub-location
                    if (
                        sub_loc is not None
                        and lead.lat is not None
                        and lead.lon is not None
                        and math.isfinite(sub_loc.lat)
                        and math.isfinite(sub_loc.lon)
                        and haversine_km(sub_loc.lat, sub_loc.lon, lead.lat, lead.lon) > 250.0
                    ):
                        continue

                    # Skip non-business pins early (landmarks, city centers, .gov, .edu)
                    if is_non_business_pin(lead):
                        continue

                    # Pre-filter by phone if listing already exists with equal or more reviews
                    p_key = normalize_phone_key(lead.phone)
                    if p_key and p_key in phone_to_lead_idx:
                        idx_match = phone_to_lead_idx[p_key]
                        if idx_match < len(filtered_leads):
                            existing_lead = filtered_leads[idx_match]
                            if (lead.reviews_count or 0) <= (existing_lead.reviews_count or 0):
                                continue

                    # Domain Deduplication: If lead has own website, check if domain was already seen
                    if lead.website_status == "Has Own Website" and lead.website_url:
                        try:
                            from backend.seo_audit.auditor import extract_root_domain
                        except Exception:
                            from urllib.parse import urlsplit
                            def extract_root_domain(url):
                                if not url:
                                    return ""
                                clean = url.strip().lower()
                                if not clean.startswith(("http://", "https://")):
                                    clean = "https://" + clean
                                try:
                                    domain = urlsplit(clean).netloc.replace("www.", "").strip()
                                    if ":" in domain:
                                        domain = domain.split(":")[0]
                                    return domain
                                except Exception:
                                    return ""
                        root_dom = extract_root_domain(lead.website_url)
                        if root_dom:
                            if root_dom in seen_root_domains:
                                # Skip duplicate practitioner or duplicate business on same root domain
                                continue
                            seen_root_domains.add(root_dom)

                    all_raw_leads.append(lead)
                    allow_unverified = bool(
                        (plan.enrichment.enabled or intel_enabled)
                        and plan.filters.website_requirement == "has_real_website"
                    )
                    if filter_lead(
                        lead,
                        plan,
                        anchor_locations=anchor_locations,
                        allow_unverified_no_website=allow_unverified,
                    ):
                        batch_candidates.append(lead)

            if not batch_candidates:
                return

            if plan.enrichment.enabled and any(l.website_status == "Has Own Website" and l.website_url for l in batch_candidates):
                from collections import Counter
                city_counts = Counter()
                for l in all_raw_leads:
                    if l.address:
                        m = re.search(r',\s*([A-Za-z\s\.]+),\s*[A-Z]{2}\s*\d{5}', l.address)
                        if m:
                            c = m.group(1).strip().strip(".,")
                            if c and len(c) > 1:
                                city_counts[c] += 1
                batch_default_city = city_counts.most_common(1)[0][0] if city_counts else None
                if not batch_default_city and plan.sub_locations:
                    for sl in plan.sub_locations:
                        parts = [p.strip() for p in sl.area_name.split(",")]
                        if len(parts) >= 2 and parts[-1]:
                            batch_default_city = parts[-1]
                            break
                        elif parts[0]:
                            batch_default_city = parts[0]
                            break

        # 0. MISSING WEBSITE DISCOVERY (10-worker 2-stage check for 'No Website' leads)
        if (plan.enrichment.enabled or plan.filters.website_requirement == "no_website") and any(l.website_status == "No Website" for l in batch_candidates):
            try:
                from agent.website_verifier import verify_missing_websites_concurrently
                if job_id:
                    update_job_sync(job_id, current_area=f"{sub_loc.area_name} — Verifying missing websites...")
                verify_missing_websites_concurrently(
                    batch_candidates,
                    country_code=plan.country_code,
                    max_workers=10 if concurrent_jobs <= 2 else enrich_workers,
                    stop_event=stop_event,
                )
                if plan.filters.website_requirement == "no_website":
                    batch_candidates = [
                        l for l in batch_candidates
                        if l.website_status in ("No Website", "Social Link Only")
                    ]
                elif plan.filters.website_requirement == "has_real_website":
                    batch_candidates = [
                        l for l in batch_candidates
                        if l.website_status == "Has Own Website" and l.website_url
                    ]
            except Exception as ver_err:
                print(f"    -> [Website Verifier] Skipped due to error: {ver_err}", flush=True)

        # 1. IMMEDIATE WEBSITE DEEP SCRAPING (1-by-1 real-time streaming)
        if (plan.enrichment.enabled or intel_enabled) and any(l.website_status == "Has Own Website" and l.website_url for l in batch_candidates):
            enrichable = [l for l in batch_candidates if l.website_status == "Has Own Website" and l.website_url]
            non_enrichable = [l for l in batch_candidates if l.website_status != "Has Own Website" or not l.website_url]

            # Stream non-website leads immediately unless Website Intelligence is active (website-less leads are skipped)
            if not intel_enabled:
                for lead in non_enrichable:
                    if stop_event and stop_event.is_set():
                        break
                    save_and_stream_lead(lead)

            # Deep scrape company websites with concurrent streaming callback
            if enrichable and not (stop_event and stop_event.is_set()):
                print(f"    -> [Website Scraper] Deep scraping {len(enrichable)} websites for verified emails & contact info...", flush=True)
                if job_id:
                    update_job_sync(job_id, current_area=f"{sub_loc.area_name} — Deep scraping {len(enrichable)} websites...")

                enrich_leads_concurrently(
                    enrichable,
                    country_code=plan.country_code,
                    extract_email_opt=plan.enrichment.extract_emails,
                    extract_social_opt=plan.enrichment.extract_socials,
                    detect_cms_opt=plan.enrichment.detect_cms,
                    audit_seo_opt=bool(getattr(plan.enrichment, "audit_seo", False)),
                    seo_run_pagespeed=bool(getattr(plan.enrichment, "seo_run_pagespeed", False)),
                    seo_run_open_pagerank=bool(getattr(plan.enrichment, "seo_run_open_pagerank", False)),
                    max_workers=enrich_workers,
                    max_pages_per_site=5,
                    stop_event=stop_event,
                    on_lead_completed=save_and_stream_lead,
                    default_target_city=batch_default_city,
                    website_intel_hook=_website_intel_hook,
                )
        elif not intel_enabled:
            # Google Maps only: Stream every lead 1-by-1 immediately
            for lead in batch_candidates:
                if stop_event and stop_event.is_set():
                    break
                save_and_stream_lead(lead)

    def run_subloc_task(idx: int, sub_loc: Any, keyword: str, is_expansion: bool = False) -> None:
        nonlocal completed_tasks, job_status
        if stop_event and stop_event.is_set():
            with state_lock:
                if job_status == "running":
                    job_status = "stopped"
            return
        with state_lock:
            if job_status in ("limit_reached", "completed", "stopped"):
                return
            if effective_limit and _target_progress_count() >= effective_limit:
                return
            leads_snapshot = len(filtered_leads)

        search_desc = f"'{keyword}' in {sub_loc.area_name}"
        prefix = "(Expansion) " if is_expansion else ""
        if job_id:
            update_job_sync(job_id, current_area=search_desc, leads_count=leads_snapshot)

        search_gmaps_sublocation(
            keyword=keyword,
            area_name=sub_loc.area_name,
            lat=sub_loc.lat,
            lon=sub_loc.lon,
            radius=sub_loc.radius,
            max_pages=plan.filters.max_pages_per_search,
            gl=plan.country_code,
            hl=plan.language,
            stop_event=stop_event,
            on_page_leads=lambda page_leads, sl=sub_loc: handle_page_leads(page_leads, sub_loc=sl),
            job_id=job_id,
            worker_id=idx,
        )

        with state_lock:
            completed_tasks += 1
            done_count = completed_tasks
            raw_count = len(all_raw_leads)
            filt_count = len(filtered_leads)

        print(
            f"[{done_count}/{total_tasks}] {prefix}Scraped {search_desc} -> "
            f"{raw_count} raw discovered, {filt_count} qualified (Target: {effective_limit or 'Unlimited'})",
            flush=True,
        )

        if on_progress:
            try:
                on_progress(done_count, total_tasks, search_desc, filt_count)
            except Exception as prog_err:
                print(f"[Warning] on_progress callback error: {prog_err}")

    def execute_task_pool(tasks: List[tuple], start_idx: int = 0, is_expansion: bool = False) -> None:
        if not tasks:
            return
        with ThreadPoolExecutor(max_workers=max_subloc_workers) as executor:
            futures = []
            for offset, (sub_loc, keyword) in enumerate(tasks):
                if stop_event and stop_event.is_set():
                    break
                with state_lock:
                    if job_status in ("limit_reached", "completed", "stopped"):
                        break
                futures.append(
                    executor.submit(run_subloc_task, start_idx + offset, sub_loc, keyword, is_expansion)
                )
            for fut in as_completed(futures):
                try:
                    fut.result()
                except Exception as task_err:
                    print(f"[Warning] Parallel sub-location worker error: {task_err}", flush=True)

    try:
        # Step 1: Scrape all initial sub-locations and keywords concurrently
        execute_task_pool(initial_tasks, start_idx=0, is_expansion=False)
        if intel_batch_queue is not None:
            intel_batch_queue.drain(timeout=25.0)
        next_worker_idx = len(initial_tasks)

        # Dynamic Geo-Expansion Loop: If target leads not yet reached and more leads needed,
        # expand search grid dynamically to neighboring sectors to satisfy user's goal
        expansion_round = 1
        max_expansion_rounds = 2 if (intel_enabled and effective_limit and effective_limit <= 20) else 5
        max_expansion_seconds = 120.0 if (intel_enabled and effective_limit and effective_limit <= 20) else 420.0
        while (
            effective_limit
            and _target_progress_count() < effective_limit
            and not (stop_event and stop_event.is_set())
            and job_status == "running"
            and expansion_round <= max_expansion_rounds
            and (time.time() - start_time) < max_expansion_seconds
        ):
            from agent.planner import expand_sub_locations_for_target
            current_count = len(plan.sub_locations)
            expanded_locs = expand_sub_locations_for_target(
                base_sub_locations=plan.sub_locations,
                target_leads=int(effective_limit * (1 + 0.5 * expansion_round)),
                keywords=plan.keywords,
                country_code=plan.country_code or "bd",
                min_additional_locations=6 * expansion_round,
                anchor_locations=anchor_locations,
            )
            new_locs = expanded_locs[current_count:]
            if not new_locs:
                break

            expansion_tasks: List[tuple] = []
            for sub_loc in new_locs:
                for keyword in plan.keywords:
                    if try_claim_location_task(sub_loc, keyword):
                        expansion_tasks.append((sub_loc, keyword))

            plan.sub_locations.extend(new_locs)
            if not expansion_tasks:
                expansion_round += 1
                continue

            total_tasks += len(expansion_tasks)
            print(
                f"\n[Dynamic Expansion] Expanding search grid with {len(new_locs)} additional micro-zones "
                f"({len(expansion_tasks)} unique searches) to reach target ({_target_progress_count()}/{effective_limit} leads)...",
                flush=True,
            )

            execute_task_pool(expansion_tasks, start_idx=next_worker_idx, is_expansion=True)
            if intel_batch_queue is not None:
                intel_batch_queue.drain(timeout=25.0)
            next_worker_idx += len(expansion_tasks)
            expansion_round += 1
    finally:
        if intel_batch_queue is not None:
            if not (stop_event and stop_event.is_set() and job_status in ("running", "stopped")):
                intel_batch_queue.drain(timeout=25.0)
            intel_batch_queue.close()

    # Determine status if not stopped/limit_reached
    if job_status == "running":
        if stop_event and stop_event.is_set():
            job_status = "stopped"
        else:
            job_status = "completed"

    elapsed_duration = round(time.time() - start_time, 1)
    pipeline_log(f"[Deduplication & Filtering] {len(filtered_leads)}/{len(all_raw_leads)} unique leads qualified and enriched. Status: {job_status}. Runtime: {elapsed_duration}s", "SUCCESS" if job_status == "completed" else "INFO")

    # Trim matched leads to exact target requested while preserving Bonus leads
    if plan.target_leads:
        if intel_enabled:
            matched_list = [l for l in filtered_leads if not _is_bonus_lead(l)][:plan.target_leads]
            bonus_list = [l for l in filtered_leads if _is_bonus_lead(l)][:bonus_cap]
            filtered_leads = matched_list + bonus_list
        elif len(filtered_leads) > plan.target_leads:
            dropped_leads = filtered_leads[plan.target_leads:]
            filtered_leads = filtered_leads[:plan.target_leads]
            if job_id:
                dropped_ids = {d.place_id for d in dropped_leads}
                pending_db_leads[:] = [l for l in pending_db_leads if l.place_id not in dropped_ids]
                for d in dropped_leads:
                    try:
                        delete_temp_lead_sync(job_id, d.place_id)
                    except Exception:
                        pass

    # Flush any remaining leads from the buffer to SQLite
    if job_id:
        flush_pending_db_leads()

    # Reconcile temp_leads so a job with website_intelligence OFF never retains > target_leads
    # or stale replaced duplicates in temp_store.
    if job_id and not intel_enabled:
        keep_ids = {l.place_id for l in filtered_leads}
        try:
            stored_leads = get_temp_leads_sync(job_id)
            for s_lead in stored_leads:
                if s_lead.place_id not in keep_ids:
                    delete_temp_lead_sync(job_id, s_lead.place_id)
        except Exception:
            pass

    # Update final state in temp_store
    if job_id:
        update_job_sync(
            job_id,
            status=job_status,
            current_area="Done" if job_status == "completed" else job_status.capitalize(),
            leads_count=_target_progress_count() if intel_enabled else len(filtered_leads),
            duration_seconds=elapsed_duration,
        )

    # Cloud sync is handled by the API layer (`backend.cloud_store`) after the
    # job finishes, so the pipeline stays independent of network storage.

    # Step 4: Export to JSON & CSV (if requested)
    json_path = None
    csv_path = None
    if export_files:
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        json_path = str(LEADS_DIR / f"leads_{timestamp}.json")
        csv_path = str(LEADS_DIR / f"leads_{timestamp}.csv")
        xlsx_path = str(LEADS_DIR / f"leads_{timestamp}.xlsx")

        export_leads_to_json(filtered_leads, json_path)
        export_leads_to_csv(filtered_leads, csv_path)

        try:
            from backend.excel_exporter import generate_leads_excel
            excel_bytes = generate_leads_excel(filtered_leads, title="Verified Leads", include_enrichment=plan.enrichment.enabled)
            with open(xlsx_path, "wb") as xf:
                xf.write(excel_bytes)
        except Exception as xerr:
            print(f"[Warning] XLSX export failed: {xerr}")

        pipeline_log(f"[Export] Results saved to JSON ({json_path}), CSV ({csv_path}), and XLSX ({xlsx_path})", "INFO")

    return {
        "job_id": job_id,
        "status": job_status,
        "duration_seconds": elapsed_duration,
        "total_raw": len(all_raw_leads),
        "total_filtered": len(filtered_leads),
        "json_path": json_path,
        "csv_path": csv_path,
        "xlsx_path": xlsx_path if export_files else None,
        "leads": filtered_leads,
    }


def run_pipeline(
    plan: ActionPlan,
    job_id: Optional[str] = None,
    session_owner: Optional[str] = None,
    is_authenticated: bool = False,
    stop_event: Optional[Any] = None,
    on_progress: Optional[Callable[[int, int, str, int], None]] = None,
    on_batch: Optional[Callable[[str, List[LeadItem]], None]] = None,
    max_leads_limit: Optional[int] = None,
    export_files: bool = True,
) -> Dict[str, Any]:
    """Thread-safe wrapper tracking active concurrent pipelines for adaptive 3-OCPU worker scaling."""
    global _ACTIVE_PIPELINES
    with _ACTIVE_PIPELINES_LOCK:
        _ACTIVE_PIPELINES += 1
        concurrent_jobs = _ACTIVE_PIPELINES
    try:
        return _run_pipeline_impl(
            plan=plan,
            job_id=job_id,
            session_owner=session_owner,
            is_authenticated=is_authenticated,
            stop_event=stop_event,
            on_progress=on_progress,
            on_batch=on_batch,
            max_leads_limit=max_leads_limit,
            export_files=export_files,
            concurrent_jobs=concurrent_jobs,
        )
    finally:
        with _ACTIVE_PIPELINES_LOCK:
            _ACTIVE_PIPELINES = max(0, _ACTIVE_PIPELINES - 1)
