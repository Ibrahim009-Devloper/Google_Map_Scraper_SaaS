"""
Supabase cloud sync for jobs and harvested leads.

Uses the `app_jobs` and `app_leads` tables created by
`backend/supabase_app_schema.sql`. When Supabase is unavailable every function
returns False quietly; the local SQLite buffer remains the source of truth.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
from typing import Any, Dict, List, Optional, Union

from agent.schemas import LeadItem
from backend import user_store


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat()


def _lead_dict(lead: Union[LeadItem, Dict[str, Any]]) -> Dict[str, Any]:
    if isinstance(lead, LeadItem):
        return lead.model_dump()
    return dict(lead)


def _place_key(data: Dict[str, Any]) -> str:
    place_id = str(data.get("place_id") or "").strip()
    if place_id:
        return place_id
    raw = f"{data.get('name', '')}|{data.get('address', '')}|{data.get('phone', '')}"
    return "gen_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _client():
    if not user_store.cloud_available():
        return None
    return user_store.cloud_client()


def sync_job_start(
    job_id: str,
    user_email: str,
    prompt: str,
    target_leads: int,
    scrape_website: bool = False,
) -> bool:
    client = _client()
    if client is None:
        return False
    try:
        client.table("app_jobs").upsert(
            {
                "job_id": job_id,
                "user_email": (user_email or "").strip().lower(),
                "prompt": prompt,
                "status": "running",
                "target_leads": int(target_leads or 0),
                "leads_scraped": 0,
                "scrape_website": bool(scrape_website),
                "current_area": "Initializing AI Geo-Planner...",
                "created_at": _now(),
                "updated_at": _now(),
            },
            on_conflict="job_id",
        ).execute()
        return True
    except Exception as exc:
        print(f"[CloudSync] job start skipped: {exc}", flush=True)
        return False


def sync_job_update(
    job_id: str,
    status: Optional[str] = None,
    leads_scraped: Optional[int] = None,
    current_area: Optional[str] = None,
    error_message: Optional[str] = None,
) -> bool:
    client = _client()
    if client is None:
        return False
    payload: Dict[str, Any] = {"updated_at": _now()}
    if status is not None:
        payload["status"] = status
    if leads_scraped is not None:
        payload["leads_scraped"] = int(leads_scraped)
    if current_area is not None:
        payload["current_area"] = current_area
    if error_message is not None:
        payload["error_message"] = str(error_message)[:1000]
    try:
        client.table("app_jobs").update(payload).eq("job_id", job_id).execute()
        return True
    except Exception as exc:
        print(f"[CloudSync] job update skipped: {exc}", flush=True)
        return False


def sync_job_leads(
    job_id: str,
    user_email: str,
    leads: List[Union[LeadItem, Dict[str, Any]]],
    batch_size: int = 50,
) -> int:
    client = _client()
    if client is None or not leads:
        return 0

    records: List[Dict[str, Any]] = []
    for lead in leads:
        data = _lead_dict(lead)
        place_id = _place_key(data)
        emails = data.get("emails") or []
        socials = data.get("social_links") or {}
        if hasattr(socials, "model_dump"):
            socials = socials.model_dump()
        records.append(
            {
                "job_id": job_id,
                "user_email": (user_email or "").strip().lower(),
                "place_id": place_id,
                "name": data.get("name") or "",
                "phone": data.get("phone"),
                "website_url": data.get("website_url"),
                "emails": emails,
                "social_links": socials,
                "address": data.get("address"),
                "rating": data.get("rating"),
                "lead_json": data,
                "created_at": _now(),
            }
        )

    saved = 0
    try:
        for i in range(0, len(records), batch_size):
            chunk = records[i : i + batch_size]
            client.table("app_leads").upsert(
                chunk, on_conflict="job_id,place_id"
            ).execute()
            saved += len(chunk)
    except Exception as exc:
        print(f"[CloudSync] lead sync skipped: {exc}", flush=True)
    return saved


def sync_job_finish(
    job_id: str,
    user_email: str,
    status: str,
    leads: List[Union[LeadItem, Dict[str, Any]]],
    error_message: Optional[str] = None,
) -> bool:
    saved = sync_job_leads(job_id, user_email, leads)
    sync_job_update(
        job_id=job_id,
        status=status,
        leads_scraped=len(leads),
        current_area="Job Completed" if status == "completed" else status.capitalize(),
        error_message=error_message,
    )
    return saved > 0 or len(leads) == 0


def get_cloud_leads(job_id: str, limit: int = 500) -> List[Dict[str, Any]]:
    client = _client()
    if client is None:
        return []
    try:
        resp = (
            client.table("app_leads")
            .select("lead_json")
            .eq("job_id", job_id)
            .limit(limit)
            .execute()
        )
        return [row.get("lead_json") or {} for row in (resp.data or [])]
    except Exception as exc:
        print(f"[CloudSync] lead read skipped: {exc}", flush=True)
        return []


def load_custom_proxies() -> Optional[List[str]]:
    """Loads custom proxy URLs from Supabase `public.custom_proxies` (None if unavailable)."""
    client = _client()
    if client is None:
        return None
    try:
        resp = (
            client.table("custom_proxies")
            .select("proxy_url")
            .order("created_at")
            .limit(2500)
            .execute()
        )
        return [
            str(row["proxy_url"]).strip()
            for row in (resp.data or [])
            if row.get("proxy_url")
        ]
    except Exception as exc:
        print(f"[CloudSync] custom_proxies load skipped: {exc}", flush=True)
        return None


def save_custom_proxies(proxies: List[str]) -> bool:
    """Persists the full custom proxy list to Supabase `public.custom_proxies`."""
    client = _client()
    if client is None:
        return False
    try:
        cleaned = [str(p).strip() for p in proxies if str(p).strip()]
        now = _now()
        if not cleaned:
            client.table("custom_proxies").delete().neq("id", "").execute()
            return True

        rows = [
            {
                "id": hashlib.sha256(p.encode("utf-8")).hexdigest()[:24],
                "proxy_url": p,
                "updated_at": now,
            }
            for p in cleaned
        ]
        # Upsert current proxies, then remove any proxies no longer in the list.
        for i in range(0, len(rows), 200):
            client.table("custom_proxies").upsert(
                rows[i : i + 200], on_conflict="id"
            ).execute()
        keep_ids = {r["id"] for r in rows}
        existing_resp = client.table("custom_proxies").select("id").limit(2500).execute()
        stale_ids = [
            row["id"]
            for row in (existing_resp.data or [])
            if row.get("id") and row["id"] not in keep_ids
        ]
        for i in range(0, len(stale_ids), 200):
            client.table("custom_proxies").delete().in_("id", stale_ids[i : i + 200]).execute()
        return True
    except Exception as exc:
        print(f"[CloudSync] custom_proxies save skipped: {exc}", flush=True)
        return False

