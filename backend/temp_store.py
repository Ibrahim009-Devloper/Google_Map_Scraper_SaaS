"""
Local SQLite Temp Buffer (WAL Mode) for Live Jobs & Anonymous Sessions.
Provides zero data loss on cancellation/crash, live batch caching,
and quota tracking for unauthenticated users.
"""

import os
import json
import hashlib
import sqlite3
import datetime
import threading
import asyncio
import tempfile
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple, Union

import aiosqlite

from config import TEMP_DB_PATH, ANONYMOUS_LEAD_LIMIT, ANONYMOUS_JOB_LIMIT
from agent.schemas import LeadItem

# Concurrency Locks to serialize batch writes across concurrent threads and coroutines
_sync_db_lock = threading.Lock()
_async_db_lock = asyncio.Lock()


# ============================================================================
# Supabase / Postgres-first runtime store.
# Render has no persistent disk, so cloud rows are the source of truth whenever
# Supabase is configured. SQLite remains a local fallback for development only.
# ============================================================================

def _cloud_client():
    """
    Returns an authenticated Supabase client for jobs/leads ONLY when STORE_LEADS_IN_SUPABASE=true.
    By default, jobs and leads stay in fast local SQLite WAL while user accounts remain in Supabase.
    """
    try:
        from config import STORE_LEADS_IN_SUPABASE
        if not STORE_LEADS_IN_SUPABASE:
            return None
        from backend import user_store
        if user_store.cloud_available():
            return user_store.cloud_client()
    except Exception as exc:
        print(f"[TempStore] cloud client unavailable: {exc}", flush=True)
    return None


def _iso_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _safe_metadata(metadata: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Makes metadata safe for a Supabase jsonb column (never stores secrets by design)."""
    if not metadata:
        return {}
    try:
        return json.loads(json.dumps(metadata, ensure_ascii=False, default=str))
    except Exception:
        return {"value": str(metadata)[:500]}


def _write_local_system_log(
    level: str,
    source: str,
    message: str,
    job_id: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    """Direct local-only log write used for storage errors (no recursion into cloud)."""
    try:
        with _sync_db_lock:
            with get_sync_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO system_logs (timestamp, level, source, message, job_id, metadata)
                    VALUES (CURRENT_TIMESTAMP, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(level or "INFO").upper(),
                        str(source or "backend"),
                        str(message)[:4000],
                        job_id,
                        json.dumps(_safe_metadata(metadata), ensure_ascii=False),
                    ),
                )
                conn.commit()
    except Exception:
        pass


def _cloud_error(action: str, exc: Exception) -> None:
    """Reports a Supabase runtime failure without hiding it behind a silent fallback."""
    message = f"Supabase {action} failed: {exc}"
    print(f"[TempStore][Supabase] {message}", flush=True)
    _write_local_system_log("ERROR", "storage", message, metadata={"action": action})


def _cloud_job_to_local(row: Dict[str, Any]) -> Dict[str, Any]:
    """Maps an app_jobs cloud row to the active_jobs shape used by the app."""
    return {
        "job_id": row.get("job_id"),
        "session_owner": row.get("session_owner") or "",
        "is_authenticated": 1 if row.get("is_authenticated") else 0,
        "user_email": row.get("user_email"),
        "prompt": row.get("prompt") or "",
        "scrape_website": 1 if row.get("scrape_website") else 0,
        "audit_seo": 1 if row.get("audit_seo") else 0,
        "status": row.get("status") or "running",
        "current_area": row.get("current_area") or "Initializing AI Planner...",
        "leads_count": int(row.get("leads_scraped") or 0),
        "target_leads": int(row.get("target_leads") or 100),
        "duration_seconds": float(row.get("duration_seconds") or 0.0),
        "error_message": row.get("error_message"),
        "started_at": str(row.get("started_at") or ""),
        "completed_at": str(row.get("completed_at") or ""),
        "created_at": str(row.get("created_at") or ""),
        "updated_at": str(row.get("updated_at") or ""),
    }


def _parse_cloud_json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except Exception:
            return value
    return value


def _place_key(data: Dict[str, Any]) -> str:
    place_id = str(data.get("place_id") or "").strip()
    if place_id:
        return place_id
    raw = f"{data.get('name', '')}|{data.get('address', '')}|{data.get('phone', '')}"
    return "gen_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _lead_from_cloud(row: Dict[str, Any]) -> Optional[LeadItem]:
    data = _parse_cloud_json(row.get("lead_json"))
    if not isinstance(data, dict):
        data = {}
    if not data.get("place_id"):
        data["place_id"] = row.get("place_id") or _place_key(data)
    try:
        return LeadItem.model_validate(data)
    except Exception:
        return None


def _lead_to_cloud(job_id: str, lead: Union[LeadItem, Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if isinstance(lead, LeadItem):
        data = lead.model_dump()
    elif isinstance(lead, dict):
        data = dict(lead)
    else:
        return None
    place_id = _place_key(data)
    socials = _parse_cloud_json(data.get("social_links")) or {}
    if hasattr(socials, "model_dump"):
        socials = socials.model_dump()
    emails = data.get("emails") or []
    if isinstance(emails, str):
        emails = [emails]
    return {
        "job_id": job_id,
        "place_id": place_id,
        "name": data.get("name") or "",
        "phone": data.get("phone"),
        "website_url": data.get("website_url"),
        "emails": emails,
        "social_links": socials,
        "address": data.get("address"),
        "rating": data.get("rating"),
        "lead_json": _safe_metadata(data),
        "created_at": _iso_now(),
    }


def _chunked(items: List[Any], size: int = 100):
    for i in range(0, len(items), size):
        yield items[i : i + size]


INIT_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA busy_timeout=30000;

CREATE TABLE IF NOT EXISTS anonymous_quotas (
    identifier TEXT PRIMARY KEY,
    total_leads_scraped INTEGER DEFAULT 0,
    jobs_count INTEGER DEFAULT 0,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS active_jobs (
    job_id TEXT PRIMARY KEY,
    session_owner TEXT NOT NULL,
    is_authenticated INTEGER DEFAULT 0,
    user_email TEXT,
    prompt TEXT NOT NULL,
    scrape_website INTEGER DEFAULT 0,
    audit_seo INTEGER DEFAULT 0,
    status TEXT DEFAULT 'running',
    current_area TEXT DEFAULT 'Initializing AI Planner...',
    leads_count INTEGER DEFAULT 0,
    target_leads INTEGER DEFAULT 100,
    duration_seconds REAL DEFAULT 0.0,
    error_message TEXT,
    started_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    completed_at DATETIME,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS temp_leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    place_id TEXT NOT NULL,
    lead_json TEXT NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(job_id, place_id)
);

CREATE TABLE IF NOT EXISTS job_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
    level TEXT DEFAULT 'INFO',
    message TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_temp_leads_job_id ON temp_leads(job_id);
CREATE INDEX IF NOT EXISTS idx_active_jobs_owner ON active_jobs(session_owner);
CREATE INDEX IF NOT EXISTS idx_job_logs_job_id ON job_logs(job_id);

-- Platform-wide diagnostic events (backend actions, errors, auth, storage, etc.)
CREATE TABLE IF NOT EXISTS system_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
    level TEXT NOT NULL DEFAULT 'INFO',
    source TEXT NOT NULL DEFAULT 'backend',
    message TEXT NOT NULL,
    job_id TEXT,
    metadata TEXT
);

CREATE INDEX IF NOT EXISTS idx_system_logs_id ON system_logs(id DESC);
CREATE INDEX IF NOT EXISTS idx_system_logs_level ON system_logs(level, id DESC);
CREATE INDEX IF NOT EXISTS idx_system_logs_job ON system_logs(job_id);

CREATE TABLE IF NOT EXISTS custom_proxies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    proxy_url TEXT UNIQUE NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS owner_daily_quotas (
    session_owner TEXT NOT NULL,
    quota_date TEXT NOT NULL,
    leads_count INTEGER DEFAULT 0,
    jobs_count INTEGER DEFAULT 0,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (session_owner, quota_date)
);

CREATE TABLE IF NOT EXISTS job_proxy_stats (
    job_id TEXT NOT NULL,
    bucket_key TEXT NOT NULL,
    proxy_id TEXT NOT NULL,
    label TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'proxy',
    requests INTEGER DEFAULT 0,
    successes INTEGER DEFAULT 0,
    failures INTEGER DEFAULT 0,
    blocked INTEGER DEFAULT 0,
    block_reasons TEXT DEFAULT '[]',
    last_used_at TEXT,
    PRIMARY KEY (job_id, bucket_key)
);

CREATE INDEX IF NOT EXISTS idx_job_proxy_stats_job_id ON job_proxy_stats(job_id);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS domain_intel_cache (
    domain TEXT PRIMARY KEY,
    platform TEXT NOT NULL DEFAULT 'Custom',
    signals_json TEXT NOT NULL DEFAULT '{}',
    evidence_json TEXT NOT NULL DEFAULT '[]',
    clean_text TEXT NOT NULL DEFAULT '',
    checked_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS domain_verdict_cache (
    domain TEXT NOT NULL,
    query_hash TEXT NOT NULL,
    result_json TEXT NOT NULL,
    checked_at TEXT NOT NULL,
    PRIMARY KEY (domain, query_hash)
);

CREATE INDEX IF NOT EXISTS idx_domain_verdict_checked ON domain_verdict_cache(checked_at);
"""


def get_sync_connection() -> sqlite3.Connection:
    """Returns a synchronous SQLite connection configured with WAL mode and busy timeout."""
    conn = sqlite3.connect(str(TEMP_DB_PATH), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    return conn


def init_db_sync() -> None:
    """Synchronously initializes database tables and sets WAL mode with robust auto-migration."""
    os.makedirs(TEMP_DB_PATH.parent, exist_ok=True)
    with _sync_db_lock:
        with get_sync_connection() as conn:
            conn.executescript(INIT_SQL)
            
            # Check active_jobs existing columns
            existing_cols = {row[1] for row in conn.execute("PRAGMA table_info(active_jobs);").fetchall()}
            needed_active_jobs_cols = [
                ("scrape_website", "INTEGER DEFAULT 0"),
                ("audit_seo", "INTEGER DEFAULT 0"),
                ("user_email", "TEXT"),
                ("target_leads", "INTEGER DEFAULT 100"),
                ("duration_seconds", "REAL DEFAULT 0.0"),
                ("error_message", "TEXT"),
                ("started_at", "DATETIME"),
                ("completed_at", "DATETIME"),
            ]
            for col_name, col_type in needed_active_jobs_cols:
                if col_name not in existing_cols:
                    try:
                        conn.execute(f"ALTER TABLE active_jobs ADD COLUMN {col_name} {col_type};")
                        conn.commit()
                    except Exception as err:
                        print(f"[SQLite Migration] Note adding {col_name} to active_jobs: {err}")

            # Check anonymous_quotas existing columns
            quota_cols = {row[1] for row in conn.execute("PRAGMA table_info(anonymous_quotas);").fetchall()}
            if "jobs_count" not in quota_cols:
                try:
                    conn.execute("ALTER TABLE anonymous_quotas ADD COLUMN jobs_count INTEGER DEFAULT 0;")
                    conn.commit()
                except Exception as err:
                    print(f"[SQLite Migration] Note adding jobs_count to anonymous_quotas: {err}")


async def init_db() -> None:
    """Asynchronously initializes database tables and sets WAL mode with robust auto-migration."""
    os.makedirs(TEMP_DB_PATH.parent, exist_ok=True)
    async with _async_db_lock:
        async with aiosqlite.connect(str(TEMP_DB_PATH), timeout=30.0) as db:
            await db.execute("PRAGMA busy_timeout=30000;")
            await db.executescript(INIT_SQL)
            
            # Check active_jobs existing columns
            async with db.execute("PRAGMA table_info(active_jobs);") as cursor:
                rows = await cursor.fetchall()
                existing_cols = {row[1] for row in rows}
                
            needed_active_jobs_cols = [
                ("scrape_website", "INTEGER DEFAULT 0"),
                ("audit_seo", "INTEGER DEFAULT 0"),
                ("user_email", "TEXT"),
                ("target_leads", "INTEGER DEFAULT 100"),
                ("duration_seconds", "REAL DEFAULT 0.0"),
                ("error_message", "TEXT"),
                ("started_at", "DATETIME"),
                ("completed_at", "DATETIME"),
            ]
            for col_name, col_type in needed_active_jobs_cols:
                if col_name not in existing_cols:
                    try:
                        await db.execute(f"ALTER TABLE active_jobs ADD COLUMN {col_name} {col_type};")
                        await db.commit()
                    except Exception as err:
                        print(f"[SQLite Async Migration] Note adding {col_name} to active_jobs: {err}")

            # Check anonymous_quotas existing columns
            async with db.execute("PRAGMA table_info(anonymous_quotas);") as cursor:
                rows = await cursor.fetchall()
                quota_cols = {row[1] for row in rows}
            if "jobs_count" not in quota_cols:
                try:
                    await db.execute("ALTER TABLE anonymous_quotas ADD COLUMN jobs_count INTEGER DEFAULT 0;")
                    await db.commit()
                except Exception as err:
                    print(f"[SQLite Async Migration] Note adding jobs_count to anonymous_quotas: {err}")
            await db.commit()


# ============================================================================
# Quota Management (Anonymous Users: 100 Leads & 1 Job Limit)
# ============================================================================

def get_anonymous_quota_sync(identifier: str) -> int:
    """Returns total leads scraped so far by an IP or device fingerprint."""
    return get_anonymous_usage_sync(identifier)["total_leads_scraped"]


def get_anonymous_usage_sync(identifier: str) -> Dict[str, int]:
    """Sync: Reads anonymous quota from Supabase first, SQLite fallback second."""
    client = _cloud_client()
    if client:
        try:
            resp = (
                client.table("anonymous_quotas")
                .select("total_leads_scraped,jobs_count")
                .eq("identifier", identifier)
                .limit(1)
                .execute()
            )
            row = (resp.data or [{}])[0]
            return {
                "total_leads_scraped": int(row.get("total_leads_scraped") or 0),
                "jobs_count": int(row.get("jobs_count") or 0),
            }
        except Exception as exc:
            _cloud_error("anonymous quota read", exc)
    with get_sync_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT total_leads_scraped, COALESCE(jobs_count, 0) AS jobs_count FROM anonymous_quotas WHERE identifier = ?",
            (identifier,),
        )
        row = cursor.fetchone()
        if row:
            return {
                "total_leads_scraped": int(row["total_leads_scraped"] or 0),
                "jobs_count": int(row["jobs_count"] or 0),
            }
        return {"total_leads_scraped": 0, "jobs_count": 0}


async def get_anonymous_usage(identifier: str) -> Dict[str, int]:
    """Async: Returns total leads scraped and jobs count for unauthenticated user."""
    return await asyncio.to_thread(get_anonymous_usage_sync, identifier)


def get_owner_total_usage_sync(identifier: str) -> Dict[str, int]:
    """
    Returns total persistent lead usage and job count for an authenticated owner
    across all time (never silently resets at UTC midnight).
    """
    client = _cloud_client()
    if client:
        try:
            resp = (
                client.table("app_jobs")
                .select("leads_scraped")
                .eq("session_owner", identifier)
                .limit(5000)
                .execute()
            )
            rows = resp.data or []
            return {
                "total_leads_scraped": sum(int(r.get("leads_scraped") or 0) for r in rows),
                "jobs_count": len(rows),
            }
        except Exception as exc:
            _cloud_error("owner total usage read", exc)
    with get_sync_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT COALESCE(SUM(leads_count), 0) AS leads,
                   COALESCE(SUM(jobs_count), 0) AS jobs
            FROM owner_daily_quotas
            WHERE session_owner = ?
            """,
            (identifier,),
        )
        qrow = cursor.fetchone()
        cursor.execute(
            """
            SELECT COALESCE(SUM(leads_count), 0) AS leads,
                   COUNT(*) AS jobs
            FROM active_jobs
            WHERE session_owner = ?
            """,
            (identifier,),
        )
        row = cursor.fetchone()
        q_leads = int(qrow["leads"] or 0) if qrow else 0
        q_jobs = int(qrow["jobs"] or 0) if qrow else 0
        j_leads = int(row["leads"] or 0) if row else 0
        j_jobs = int(row["jobs"] or 0) if row else 0
        return {
            "total_leads_scraped": max(q_leads, j_leads),
            "jobs_count": max(q_jobs, j_jobs),
        }


def get_owner_usage_today_sync(identifier: str) -> Dict[str, int]:
    """Returns today's lead total and job count for an authenticated owner."""
    client = _cloud_client()
    if client:
        try:
            today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
            resp = (
                client.table("app_jobs")
                .select("leads_scraped")
                .eq("session_owner", identifier)
                .gte("created_at", today)
                .limit(2000)
                .execute()
            )
            rows = resp.data or []
            return {
                "total_leads_scraped": sum(int(r.get("leads_scraped") or 0) for r in rows),
                "jobs_count": len(rows),
            }
        except Exception as exc:
            _cloud_error("owner usage read", exc)
    with get_sync_connection() as conn:
        cursor = conn.cursor()
        today_str = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        cursor.execute(
            """
            SELECT leads_count, jobs_count
            FROM owner_daily_quotas
            WHERE session_owner = ? AND quota_date = ?
            """,
            (identifier, today_str),
        )
        qrow = cursor.fetchone()
        cursor.execute(
            """
            SELECT COALESCE(SUM(leads_count), 0) AS leads,
                   COUNT(*) AS jobs
            FROM active_jobs
            WHERE session_owner = ?
              AND date(created_at) = date('now')
            """,
            (identifier,),
        )
        row = cursor.fetchone()
        q_leads = int(qrow["leads_count"] or 0) if qrow else 0
        q_jobs = int(qrow["jobs_count"] or 0) if qrow else 0
        j_leads = int(row["leads"] or 0) if row else 0
        j_jobs = int(row["jobs"] or 0) if row else 0
        return {
            "total_leads_scraped": max(q_leads, j_leads),
            "jobs_count": max(q_jobs, j_jobs),
        }


async def record_anonymous_job_start(identifier: str) -> None:
    """Increments jobs_count for an unauthenticated user upon starting a scrape job."""
    await asyncio.to_thread(_record_anonymous_job_start_sync, identifier)


def _record_anonymous_job_start_sync(identifier: str) -> None:
    client = _cloud_client()
    if client:
        try:
            current = get_anonymous_usage_sync(identifier)
            client.table("anonymous_quotas").upsert(
                {
                    "identifier": identifier,
                    "total_leads_scraped": current["total_leads_scraped"],
                    "jobs_count": current["jobs_count"] + 1,
                    "updated_at": _iso_now(),
                },
                on_conflict="identifier",
            ).execute()
            return
        except Exception as exc:
            _cloud_error("anonymous job-start write", exc)
    with _sync_db_lock:
        with get_sync_connection() as conn:
            conn.execute(
                """
                INSERT INTO anonymous_quotas (identifier, total_leads_scraped, jobs_count, updated_at)
                VALUES (?, 0, 1, CURRENT_TIMESTAMP)
                ON CONFLICT(identifier) DO UPDATE SET
                    jobs_count = COALESCE(jobs_count, 0) + 1,
                    updated_at = CURRENT_TIMESTAMP;
                """,
                (identifier,),
            )
            conn.commit()


async def get_anonymous_quota(identifier: str) -> int:
    """Async: Returns total leads scraped so far by an IP or device fingerprint."""
    usage = await get_anonymous_usage(identifier)
    return usage["total_leads_scraped"]


def increment_anonymous_quota_sync(identifier: str, count: int) -> int:
    """Increments the scraped count for an identifier and returns new total."""
    if count <= 0:
        return get_anonymous_quota_sync(identifier)
    client = _cloud_client()
    if client:
        try:
            current = get_anonymous_usage_sync(identifier)
            total = current["total_leads_scraped"] + count
            client.table("anonymous_quotas").upsert(
                {
                    "identifier": identifier,
                    "total_leads_scraped": total,
                    "jobs_count": current["jobs_count"],
                    "updated_at": _iso_now(),
                },
                on_conflict="identifier",
            ).execute()
            return total
        except Exception as exc:
            _cloud_error("anonymous quota increment", exc)
    with _sync_db_lock:
        with get_sync_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO anonymous_quotas (identifier, total_leads_scraped, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(identifier) DO UPDATE SET
                    total_leads_scraped = total_leads_scraped + excluded.total_leads_scraped,
                    updated_at = CURRENT_TIMESTAMP
                RETURNING total_leads_scraped;
                """,
                (identifier, count),
            )
            row = cursor.fetchone()
            conn.commit()
            return row[0] if row else count


async def increment_anonymous_quota(identifier: str, count: int) -> int:
    """Async: Increments the scraped count for an identifier and returns new total."""
    if count <= 0:
        return await get_anonymous_quota(identifier)
    return await asyncio.to_thread(increment_anonymous_quota_sync, identifier, count)


async def reset_anonymous_quota(identifier: str) -> None:
    """Async: Resets anonymous quota for an identifier back to 0."""
    await asyncio.to_thread(reset_anonymous_quota_sync, identifier)


def reset_anonymous_quota_sync(identifier: str) -> None:
    """Sync: Resets anonymous quota for an identifier back to 0."""
    client = _cloud_client()
    if client:
        try:
            client.table("anonymous_quotas").upsert(
                {
                    "identifier": identifier,
                    "total_leads_scraped": 0,
                    "jobs_count": 0,
                    "updated_at": _iso_now(),
                },
                on_conflict="identifier",
            ).execute()
            return
        except Exception as exc:
            _cloud_error("anonymous quota reset", exc)
    with _sync_db_lock:
        with get_sync_connection() as conn:
            conn.execute(
                "UPDATE anonymous_quotas SET total_leads_scraped = 0 WHERE identifier = ?",
                (identifier,),
            )
            conn.commit()


# ============================================================================
# Job State Management
# ============================================================================

def create_job_sync(
    job_id: str,
    session_owner: str,
    is_authenticated: bool,
    prompt: str,
    scrape_website: bool = False,
    audit_seo: bool = False,
    user_email: Optional[str] = None,
    target_leads: int = 100,
) -> Dict[str, Any]:
    """Creates a new active scraping job in Supabase (primary) or SQLite (fallback)."""
    client = _cloud_client()
    now = _iso_now()
    job = {
        "job_id": job_id,
        "session_owner": session_owner,
        "is_authenticated": is_authenticated,
        "user_email": user_email,
        "prompt": prompt,
        "scrape_website": bool(scrape_website),
        "audit_seo": bool(audit_seo),
        "status": "running",
        "current_area": "Initializing AI Planner...",
        "leads_count": 0,
        "target_leads": int(target_leads or 100),
        "duration_seconds": 0.0,
        "started_at": now,
        "created_at": now,
        "updated_at": now,
    }
    if client:
        try:
            client.table("app_jobs").upsert(
                {
                    "job_id": job_id,
                    "session_owner": session_owner,
                    "is_authenticated": bool(is_authenticated),
                    "user_email": user_email,
                    "prompt": prompt,
                    "scrape_website": bool(scrape_website),
                    "audit_seo": bool(audit_seo),
                    "status": "running",
                    "current_area": "Initializing AI Planner...",
                    "leads_scraped": 0,
                    "target_leads": int(target_leads or 100),
                    "duration_seconds": 0.0,
                    "started_at": now,
                    "created_at": now,
                    "updated_at": now,
                },
                on_conflict="job_id",
            ).execute()
            return job
        except Exception as exc:
            _cloud_error("job create", exc)
    with _sync_db_lock:
        with get_sync_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT OR REPLACE INTO active_jobs (
                    job_id, session_owner, is_authenticated, user_email, prompt, scrape_website, audit_seo,
                    status, current_area, leads_count, target_leads, duration_seconds, started_at, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'running', 'Initializing AI Planner...', 0, ?, 0.0, ?, ?)
                """,
                (
                    job_id, session_owner, 1 if is_authenticated else 0, user_email, prompt,
                    1 if scrape_website else 0, 1 if audit_seo else 0, target_leads, now, now,
                ),
            )
            conn.commit()
    return job


async def create_job(
    job_id: str,
    session_owner: str,
    is_authenticated: bool,
    prompt: str,
    scrape_website: bool = False,
    audit_seo: bool = False,
    user_email: Optional[str] = None,
    target_leads: int = 100,
) -> Dict[str, Any]:
    """Async: Creates a new active scraping job record."""
    return await asyncio.to_thread(
        create_job_sync,
        job_id,
        session_owner,
        is_authenticated,
        prompt,
        scrape_website,
        audit_seo,
        user_email,
        target_leads,
    )


def update_job_sync(
    job_id: str,
    status: Optional[str] = None,
    current_area: Optional[str] = None,
    leads_count: Optional[int] = None,
    target_leads: Optional[int] = None,
    duration_seconds: Optional[float] = None,
    error_message: Optional[str] = None,
    completed_at: Optional[str] = None,
) -> None:
    """Updates job progress, status, duration, error, or current area synchronously."""
    if status is None and current_area is None and leads_count is None and target_leads is None \
            and duration_seconds is None and error_message is None and completed_at is None:
        return

    client = _cloud_client()
    if client:
        try:
            payload: Dict[str, Any] = {"updated_at": _iso_now()}
            terminal = status in ("completed", "stopped", "failed", "limit_reached")
            if status is not None:
                payload["status"] = status
                if terminal and completed_at is None:
                    payload["completed_at"] = _iso_now()
            if completed_at is not None:
                payload["completed_at"] = completed_at
            if current_area is not None:
                payload["current_area"] = current_area
            if leads_count is not None:
                payload["leads_scraped"] = int(leads_count)
            if target_leads is not None:
                payload["target_leads"] = int(target_leads)
            if duration_seconds is not None:
                payload["duration_seconds"] = float(duration_seconds)
            if error_message is not None:
                payload["error_message"] = str(error_message)[:1000]
            client.table("app_jobs").update(payload).eq("job_id", job_id).execute()
            return
        except Exception as exc:
            _cloud_error("job update", exc)

    updates = []
    params = []
    if status is not None:
        updates.append("status = ?")
        params.append(status)
        if status in ("completed", "stopped", "failed", "limit_reached") and completed_at is None:
            updates.append("completed_at = CURRENT_TIMESTAMP")
    if completed_at is not None:
        updates.append("completed_at = ?")
        params.append(completed_at)
    if current_area is not None:
        updates.append("current_area = ?")
        params.append(current_area)
    if leads_count is not None:
        updates.append("leads_count = ?")
        params.append(leads_count)
    if target_leads is not None:
        updates.append("target_leads = ?")
        params.append(target_leads)
    if duration_seconds is not None:
        updates.append("duration_seconds = ?")
        params.append(duration_seconds)
    if error_message is not None:
        updates.append("error_message = ?")
        params.append(str(error_message)[:1000])
    if not updates:
        return

    params.append(job_id)
    query = f"UPDATE active_jobs SET {', '.join(updates)} WHERE job_id = ?"
    with _sync_db_lock:
        with get_sync_connection() as conn:
            conn.execute(query, params)
            conn.commit()


async def update_job(
    job_id: str,
    status: Optional[str] = None,
    current_area: Optional[str] = None,
    leads_count: Optional[int] = None,
    target_leads: Optional[int] = None,
    duration_seconds: Optional[float] = None,
    error_message: Optional[str] = None,
    completed_at: Optional[str] = None,
) -> None:
    """Async: Updates job progress, status, duration, error, or current area."""
    await asyncio.to_thread(
        update_job_sync,
        job_id,
        status,
        current_area,
        leads_count,
        target_leads,
        duration_seconds,
        error_message,
        completed_at,
    )


def add_job_log_sync(job_id: str, message: str, level: str = "INFO") -> None:
    """Sync: Appends a diagnostic log entry to Supabase or the SQLite fallback."""
    client = _cloud_client()
    if client:
        try:
            client.table("job_logs").insert(
                {
                    "job_id": job_id,
                    "level": str(level or "INFO").upper(),
                    "message": str(message)[:4000],
                    "timestamp": _iso_now(),
                }
            ).execute()
            return
        except Exception as exc:
            _cloud_error("job log insert", exc)
    try:
        with _sync_db_lock:
            with get_sync_connection() as conn:
                conn.execute(
                    "INSERT INTO job_logs (job_id, level, message, timestamp) VALUES (?, ?, ?, CURRENT_TIMESTAMP)",
                    (job_id, str(level or "INFO").upper(), str(message)[:4000]),
                )
                conn.commit()
    except Exception as e:
        print(f"[TempStore] add_job_log_sync error: {e}")


async def add_job_log(job_id: str, message: str, level: str = "INFO") -> None:
    """Async: Appends a diagnostic log entry."""
    await asyncio.to_thread(add_job_log_sync, job_id, message, level)


def get_job_logs_sync(job_id: str) -> List[Dict[str, Any]]:
    """Sync: Retrieves all logs for a job in chronological order."""
    client = _cloud_client()
    if client:
        try:
            resp = (
                client.table("job_logs")
                .select("id,job_id,timestamp,level,message")
                .eq("job_id", job_id)
                .order("id", desc=False)
                .limit(2000)
                .execute()
            )
            return [dict(r) for r in (resp.data or [])]
        except Exception as exc:
            _cloud_error("job log read", exc)
    try:
        with get_sync_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id, job_id, timestamp, level, message FROM job_logs WHERE job_id = ? ORDER BY id ASC",
                (job_id,),
            )
            return [dict(r) for r in cursor.fetchall()]
    except Exception as e:
        print(f"[TempStore] get_job_logs_sync error: {e}")
        return []


async def get_job_logs(job_id: str) -> List[Dict[str, Any]]:
    """Async: Retrieves all logs for a job in chronological order."""
    return await asyncio.to_thread(get_job_logs_sync, job_id)


def log_event_sync(
    level: str,
    source: str,
    message: str,
    job_id: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    """Appends a platform-wide diagnostic event to Supabase or the SQLite fallback."""
    normal_level = str(level or "INFO").upper()
    normal_source = str(source or "backend")
    normal_message = str(message)[:4000]
    client = _cloud_client()
    if client:
        try:
            client.table("system_logs").insert(
                {
                    "timestamp": _iso_now(),
                    "level": normal_level,
                    "source": normal_source,
                    "message": normal_message,
                    "job_id": job_id,
                    "metadata": _safe_metadata(metadata),
                }
            ).execute()
            return
        except Exception as exc:
            _cloud_error("system log insert", exc)
    _write_local_system_log(normal_level, normal_source, normal_message, job_id, metadata)


async def log_event(
    level: str,
    source: str,
    message: str,
    job_id: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    """Async wrapper for platform-wide diagnostic events."""
    await asyncio.to_thread(log_event_sync, level, source, message, job_id, metadata)


def _all_log_rows_where(
    level: Optional[str] = None,
    source: Optional[str] = None,
    job_id: Optional[str] = None,
    search: Optional[str] = None,
    since_id: Optional[int] = None,
) -> Tuple[str, List[Any]]:
    clauses: List[str] = []
    params: List[Any] = []
    if level and level.upper() != "ALL":
        clauses.append("level = ?")
        params.append(level.upper())
    if source and source.lower() != "all":
        clauses.append("source = ?")
        params.append(source)
    if job_id:
        clauses.append("job_id = ?")
        params.append(job_id)
    if search:
        like = f"%{search.strip()}%"
        clauses.append("(message LIKE ? OR job_id LIKE ? OR source LIKE ?)")
        params.extend([like, like, like])
    if since_id:
        clauses.append("row_id > ?")
        params.append(since_id)
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


def _log_row_matches(
    row: Dict[str, Any],
    level: Optional[str],
    source: Optional[str],
    job_id: Optional[str],
    search: Optional[str],
    since_id: Optional[int],
) -> bool:
    if level and level.upper() != "ALL" and str(row.get("level") or "INFO").upper() != level.upper():
        return False
    if source and source.lower() != "all" and str(row.get("source") or "backend").lower() != source.lower():
        return False
    if job_id and str(row.get("job_id") or "") != job_id:
        return False
    if search:
        needle = search.strip().lower()
        haystack = " ".join(str(row.get(k) or "") for k in ("message", "job_id", "source")).lower()
        if needle not in haystack:
            return False
    if since_id and int(row.get("row_id") or 0) <= since_id:
        return False
    return True


def _cloud_log_rows(client, fetch_limit: int) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    system_resp = (
        client.table("system_logs")
        .select("id,timestamp,level,source,message,job_id,metadata")
        .order("id", desc=True)
        .limit(fetch_limit)
        .execute()
    )
    for row in system_resp.data or []:
        meta = _parse_cloud_json(row.get("metadata"))
        rows.append(
            {
                "row_id": int(row.get("id") or 0),
                "timestamp": str(row.get("timestamp") or ""),
                "level": str(row.get("level") or "INFO").upper(),
                "source": str(row.get("source") or "backend"),
                "message": str(row.get("message") or ""),
                "job_id": row.get("job_id"),
                "kind": "system",
                "metadata": meta,
            }
        )

    job_resp = (
        client.table("job_logs")
        .select("id,job_id,timestamp,level,message")
        .order("id", desc=True)
        .limit(fetch_limit)
        .execute()
    )
    for row in job_resp.data or []:
        rows.append(
            {
                "row_id": 1_000_000_000 + int(row.get("id") or 0),
                "timestamp": str(row.get("timestamp") or ""),
                "level": str(row.get("level") or "INFO").upper(),
                "source": "scraper",
                "message": str(row.get("message") or ""),
                "job_id": row.get("job_id"),
                "kind": "job",
                "metadata": None,
            }
        )
    return rows


def get_all_logs_sync(
    limit: int = 200,
    offset: int = 0,
    level: Optional[str] = None,
    source: Optional[str] = None,
    job_id: Optional[str] = None,
    search: Optional[str] = None,
    since_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Returns combined backend + scraper logs, newest first."""
    client = _cloud_client()
    if client:
        try:
            fetch_limit = min(max(limit + offset + 50, 500), 5000)
            rows = _cloud_log_rows(client, fetch_limit)
            filtered = [
                r for r in rows
                if _log_row_matches(r, level, source, job_id, search, since_id)
            ]
            filtered.sort(key=lambda r: (str(r.get("timestamp") or ""), int(r.get("row_id") or 0)), reverse=True)
            return {"count": len(filtered), "logs": filtered[offset : offset + limit], "source": "supabase"}
        except Exception as exc:
            _cloud_error("log console read", exc)

    union_sql = """
        SELECT id AS row_id, timestamp, level, source, message, job_id, 'system' AS kind, metadata
        FROM system_logs
        UNION ALL
        SELECT (1000000000 + id) AS row_id, timestamp, level, 'scraper' AS source,
               message, job_id, 'job' AS kind, NULL AS metadata
        FROM job_logs
    """
    where, params = _all_log_rows_where(level, source, job_id, search, since_id)
    try:
        with get_sync_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(f"SELECT COUNT(*) FROM ({union_sql}){where}", params)
            total = int(cursor.fetchone()[0])
            cursor.execute(
                f"SELECT * FROM ({union_sql}){where} ORDER BY timestamp DESC, row_id DESC LIMIT ? OFFSET ?",
                (*params, limit, offset),
            )
            logs = []
            for row in cursor.fetchall():
                item = dict(row)
                meta = item.pop("metadata", None)
                item["metadata"] = _parse_cloud_json(meta) if meta else None
                logs.append(item)
            return {"count": total, "logs": logs, "source": "local_sqlite"}
    except Exception as e:
        print(f"[TempStore] get_all_logs_sync error: {e}")
        return {"count": 0, "logs": [], "source": "local_sqlite"}


def get_log_level_counts_sync() -> Dict[str, int]:
    """Counts combined log rows per level for admin filter badges."""
    client = _cloud_client()
    if client:
        try:
            counts: Dict[str, int] = {}
            for table in ("system_logs", "job_logs"):
                resp = client.table(table).select("level").order("id", desc=True).limit(5000).execute()
                for row in resp.data or []:
                    key = str(row.get("level") or "INFO").upper()
                    counts[key] = counts.get(key, 0) + 1
            return counts
        except Exception as exc:
            _cloud_error("log level counts", exc)
    union_sql = """
        SELECT level FROM system_logs
        UNION ALL
        SELECT level FROM job_logs
    """
    try:
        with get_sync_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(f"SELECT level, COUNT(*) FROM ({union_sql}) GROUP BY level")
            return {str(row[0] or "INFO").upper(): int(row[1]) for row in cursor.fetchall()}
    except Exception as e:
        print(f"[TempStore] get_log_level_counts_sync error: {e}")
        return {}


def get_job_lead_audit_sync(limit: int = 30) -> List[Dict[str, Any]]:
    """Compares job-reported lead totals with the number of rows actually stored."""
    client = _cloud_client()
    if client:
        try:
            resp = (
                client.table("app_jobs")
                .select(
                    "job_id,prompt,status,target_leads,leads_scraped,created_at,completed_at,error_message"
                )
                .order("created_at", desc=True)
                .limit(limit)
                .execute()
            )
            jobs = resp.data or []
            job_ids = [str(j.get("job_id") or "") for j in jobs if j.get("job_id")]
            lead_counts: Dict[str, int] = {jid: 0 for jid in job_ids}
            for chunk in _chunked(job_ids, 100):
                lead_resp = client.table("app_leads").select("job_id").in_("job_id", chunk).limit(10000).execute()
                for row in lead_resp.data or []:
                    jid = str(row.get("job_id") or "")
                    if jid in lead_counts:
                        lead_counts[jid] += 1
            result = []
            for row in jobs:
                jid = str(row.get("job_id") or "")
                reported = int(row.get("leads_scraped") or 0)
                stored = int(lead_counts.get(jid, 0))
                result.append(
                    {
                        "job_id": jid,
                        "prompt": row.get("prompt"),
                        "status": row.get("status"),
                        "target_leads": int(row.get("target_leads") or 0),
                        "reported_leads": reported,
                        "stored_leads": stored,
                        "created_at": row.get("created_at"),
                        "completed_at": row.get("completed_at"),
                        "error_message": row.get("error_message"),
                        "lead_match": reported == stored,
                    }
                )
            return result
        except Exception as exc:
            _cloud_error("lead audit", exc)

    try:
        with get_sync_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT j.job_id, j.prompt, j.status, j.target_leads,
                       j.leads_count AS reported_leads,
                       (SELECT COUNT(*) FROM temp_leads WHERE job_id = j.job_id) AS stored_leads,
                       j.created_at, j.completed_at, j.error_message
                FROM active_jobs j
                ORDER BY j.created_at DESC
                LIMIT ?
                """,
                (limit,),
            )
            result = []
            for row in cursor.fetchall():
                item = dict(row)
                reported = int(item.get("reported_leads") or 0)
                stored = int(item.get("stored_leads") or 0)
                item["lead_match"] = reported == stored
                result.append(item)
            return result
    except Exception as e:
        print(f"[TempStore] get_job_lead_audit_sync error: {e}")
        return []


def get_sqlite_diagnostics_sync() -> Dict[str, Any]:
    """Reports storage source of truth, Supabase table health and the local SQLite fallback."""
    db_path = Path(TEMP_DB_PATH)
    parent = db_path.parent
    data: Dict[str, Any] = {
        "path": str(db_path),
        "parent": str(parent),
        "exists": db_path.exists(),
        "size_bytes": 0,
        "wal_size_bytes": 0,
        "shm_size_bytes": 0,
        "writable": False,
        "sqlite_version": sqlite3.sqlite_version,
        "table_counts": {},
        "error": None,
        "runtime_store": "local_sqlite",
        "cloud": {"available": False, "tables": {}, "error": None},
    }
    try:
        if db_path.exists():
            stat = db_path.stat()
            data["size_bytes"] = int(stat.st_size)
            data["last_modified_at"] = datetime.datetime.fromtimestamp(stat.st_mtime).isoformat()
        wal = Path(str(db_path) + "-wal")
        shm = Path(str(db_path) + "-shm")
        data["wal_size_bytes"] = int(wal.stat().st_size) if wal.exists() else 0
        data["shm_size_bytes"] = int(shm.stat().st_size) if shm.exists() else 0
        parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=str(parent), prefix=".writetest_", delete=True) as probe:
            probe.write(b"ok")
            probe.flush()
        data["writable"] = True
        with get_sync_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
            tables = [r[0] for r in cursor.fetchall()]
            for table in tables:
                if table.startswith("sqlite_"):
                    continue
                try:
                    cursor.execute(f"SELECT COUNT(*) FROM {table}")
                    data["table_counts"][table] = int(cursor.fetchone()[0])
                except Exception:
                    continue
            data["tables"] = tables
    except Exception as e:
        data["error"] = str(e)

    client = _cloud_client()
    if client:
        data["runtime_store"] = "supabase"
        data["cloud"]["available"] = True
        cloud_errors = []
        for table in ("app_jobs", "app_leads", "job_logs", "system_logs", "anonymous_quotas"):
            try:
                resp = client.table(table).select("*", count="exact").limit(1).execute()
                data["cloud"]["tables"][table] = {
                    "reachable": True,
                    "count": int(getattr(resp, "count", 0) or 0),
                }
            except Exception as exc:
                data["cloud"]["tables"][table] = {"reachable": False, "count": 0, "error": str(exc)[:300]}
                cloud_errors.append(f"{table}: {exc}")
        data["cloud"]["error"] = " | ".join(cloud_errors[:3]) or None
    else:
        data["cloud"]["error"] = "Supabase is not configured or unreachable; data is only in local SQLite."
    return data


def get_all_recent_jobs_sync(limit: int = 100) -> List[Dict[str, Any]]:
    """Sync: Retrieves recent platform jobs from Supabase first, SQLite fallback second."""
    client = _cloud_client()
    if client:
        try:
            resp = (
                client.table("app_jobs")
                .select("*")
                .order("created_at", desc=True)
                .limit(limit)
                .execute()
            )
            return [_cloud_job_to_local(dict(r)) for r in (resp.data or [])]
        except Exception as exc:
            _cloud_error("recent jobs read", exc)
    try:
        with get_sync_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT job_id, session_owner, is_authenticated, user_email, prompt,
                       scrape_website, status, current_area, leads_count, target_leads,
                       duration_seconds, error_message, started_at, completed_at, created_at
                FROM active_jobs
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            )
            return [dict(r) for r in cursor.fetchall()]
    except Exception as e:
        print(f"[TempStore] get_all_recent_jobs_sync error: {e}")
        return []


def get_job_sync(job_id: str) -> Optional[Dict[str, Any]]:
    """Retrieves active job record synchronously."""
    client = _cloud_client()
    if client:
        try:
            resp = (
                client.table("app_jobs")
                .select("*")
                .eq("job_id", job_id)
                .limit(1)
                .execute()
            )
            if resp.data:
                return _cloud_job_to_local(dict(resp.data[0]))
            return None
        except Exception as exc:
            _cloud_error("job read", exc)
    with get_sync_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM active_jobs WHERE job_id = ?", (job_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


async def get_job(job_id: str) -> Optional[Dict[str, Any]]:
    """Async: Retrieves active job record."""
    return await asyncio.to_thread(get_job_sync, job_id)


# ============================================================================
# Leads Storage & Retrieval
# ============================================================================

def save_temp_leads_batch_sync(
    job_id: str,
    leads: List[Union[LeadItem, Dict[str, Any]]],
    quota_increment: Optional[int] = None,
) -> int:
    """
    Saves a batch of leads to Supabase app_leads (primary) or local temp_leads.
    Deduplicates on (job_id, place_id) and keeps app_jobs.leads_scraped in sync.
    Returns the number of newly added leads.
    """
    if not leads:
        return 0

    records: List[Dict[str, Any]] = []
    seen = set()
    for lead in leads:
        record = _lead_to_cloud(job_id, lead)
        if not record or not record.get("place_id") or record["place_id"] in seen:
            continue
        seen.add(record["place_id"])
        records.append(record)
    if not records:
        return 0

    client = _cloud_client()
    if client:
        try:
            before_resp = client.table("app_leads").select("place_id").eq("job_id", job_id).limit(10000).execute()
            count_before = len(before_resp.data or [])
            for chunk in _chunked(records, 50):
                client.table("app_leads").upsert(chunk, on_conflict="job_id,place_id").execute()
            after_resp = client.table("app_leads").select("place_id").eq("job_id", job_id).limit(10000).execute()
            count_after = len(after_resp.data or [])
            client.table("app_jobs").update(
                {"leads_scraped": count_after, "updated_at": _iso_now()}
            ).eq("job_id", job_id).execute()
            return max(0, count_after - count_before)
        except Exception as exc:
            _cloud_error("lead batch save", exc)

    local_records = [
        (job_id, r["place_id"], json.dumps(r["lead_json"], ensure_ascii=False))
        for r in records
    ]
    with _sync_db_lock:
        with get_sync_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM temp_leads WHERE job_id = ?", (job_id,))
            count_before = cursor.fetchone()[0]
            cursor.executemany(
                """
                INSERT INTO temp_leads (job_id, place_id, lead_json) VALUES (?, ?, ?)
                ON CONFLICT(job_id, place_id) DO UPDATE SET lead_json = excluded.lead_json
                """,
                local_records,
            )
            cursor.execute("SELECT COUNT(*) FROM temp_leads WHERE job_id = ?", (job_id,))
            count_after = cursor.fetchone()[0]
            added_count = max(0, count_after - count_before)
            effective_quota_add = added_count if quota_increment is None else max(0, int(quota_increment))
            if quota_increment is None:
                cursor.execute("UPDATE active_jobs SET leads_count = ? WHERE job_id = ?", (count_after, job_id))
            elif effective_quota_add > 0:
                cursor.execute(
                    "UPDATE active_jobs SET leads_count = COALESCE(leads_count, 0) + ? WHERE job_id = ?",
                    (effective_quota_add, job_id),
                )
            if effective_quota_add > 0:
                cursor.execute("SELECT session_owner FROM active_jobs WHERE job_id = ?", (job_id,))
                owner_row = cursor.fetchone()
                if owner_row and owner_row[0]:
                    today_str = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
                    cursor.execute(
                        """
                        INSERT INTO owner_daily_quotas (session_owner, quota_date, leads_count, jobs_count, updated_at)
                        VALUES (?, ?, ?, 1, CURRENT_TIMESTAMP)
                        ON CONFLICT(session_owner, quota_date) DO UPDATE SET
                            leads_count = owner_daily_quotas.leads_count + excluded.leads_count,
                            updated_at = CURRENT_TIMESTAMP
                        """,
                        (owner_row[0], today_str, effective_quota_add),
                    )
            conn.commit()
            return added_count


async def save_temp_leads_batch(job_id: str, leads: List[Union[LeadItem, Dict[str, Any]]]) -> int:
    """Async: Saves a batch of leads to the active runtime store."""
    return await asyncio.to_thread(save_temp_leads_batch_sync, job_id, leads)


def delete_temp_lead_sync(job_id: str, place_id: str) -> None:
    """Sync: Deletes one lead and keeps the job lead count accurate."""
    client = _cloud_client()
    if client:
        try:
            (
                client.table("app_leads")
                .delete()
                .eq("job_id", job_id)
                .eq("place_id", place_id)
                .execute()
            )
            remaining = client.table("app_leads").select("place_id", count="exact").eq("job_id", job_id).limit(1).execute()
            new_count = int(getattr(remaining, "count", 0) or 0)
            client.table("app_jobs").update(
                {"leads_scraped": new_count, "updated_at": _iso_now()}
            ).eq("job_id", job_id).execute()
            return
        except Exception as exc:
            _cloud_error("lead delete", exc)
    with _sync_db_lock:
        with get_sync_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM temp_leads WHERE job_id = ? AND place_id = ?", (job_id, place_id))
            cursor.execute("SELECT COUNT(*) FROM temp_leads WHERE job_id = ?", (job_id,))
            new_count = cursor.fetchone()[0]
            cursor.execute("UPDATE active_jobs SET leads_count = ? WHERE job_id = ?", (new_count, job_id))
            conn.commit()


async def delete_temp_lead(job_id: str, place_id: str) -> None:
    """Async: Deletes one lead and keeps the job lead count accurate."""
    await asyncio.to_thread(delete_temp_lead_sync, job_id, place_id)


def get_temp_leads_sync(job_id: str) -> List[LeadItem]:
    """Retrieves all LeadItem objects for a job synchronously."""
    client = _cloud_client()
    if client:
        try:
            resp = (
                client.table("app_leads")
                .select("lead_json,place_id")
                .eq("job_id", job_id)
                .order("id", desc=False)
                .limit(2000)
                .execute()
            )
            leads = []
            for row in resp.data or []:
                lead = _lead_from_cloud(row)
                if lead:
                    leads.append(lead)
            return leads
        except Exception as exc:
            _cloud_error("lead read", exc)
    with get_sync_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT lead_json FROM temp_leads WHERE job_id = ? ORDER BY id ASC", (job_id,))
        leads: List[LeadItem] = []
        for row in cursor.fetchall():
            try:
                leads.append(LeadItem.model_validate_json(row["lead_json"]))
            except Exception:
                continue
        return leads


async def get_temp_leads(job_id: str) -> List[LeadItem]:
    """Async: Retrieves all LeadItem objects for a job."""
    return await asyncio.to_thread(get_temp_leads_sync, job_id)


def get_temp_leads_count_sync(job_id: str) -> int:
    """Returns the total number of leads stored for a job."""
    client = _cloud_client()
    if client:
        try:
            resp = (
                client.table("app_leads")
                .select("place_id", count="exact")
                .eq("job_id", job_id)
                .limit(1)
                .execute()
            )
            return int(getattr(resp, "count", 0) or 0)
        except Exception as exc:
            _cloud_error("lead count", exc)
    with get_sync_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM temp_leads WHERE job_id = ?", (job_id,))
        row = cursor.fetchone()
        return int(row[0] or 0) if row else 0


async def get_temp_leads_count(job_id: str) -> int:
    """Async: Returns the total number of leads stored for a job."""
    return await asyncio.to_thread(get_temp_leads_count_sync, job_id)


# ============================================================================
# Housekeeping & TTL Cleanup (Old Anonymous Sessions)
# ============================================================================

def cleanup_old_temp_data_sync(hours: int = 24) -> int:
    """
    Deletes anonymous jobs and their associated leads older than the given hours.
    Preserves verified user records if any were linked.
    """
    threshold = (
        datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=hours)
    ).isoformat()
    client = _cloud_client()
    if client:
        try:
            resp = (
                client.table("app_jobs")
                .select("job_id")
                .eq("is_authenticated", False)
                .lt("created_at", threshold)
                .limit(1000)
                .execute()
            )
            old_jobs = [str(r.get("job_id") or "") for r in (resp.data or []) if r.get("job_id")]
            for chunk in _chunked(old_jobs, 100):
                client.table("app_leads").delete().in_("job_id", chunk).execute()
                client.table("job_logs").delete().in_("job_id", chunk).execute()
                client.table("app_jobs").delete().in_("job_id", chunk).execute()
            return len(old_jobs)
        except Exception as exc:
            _cloud_error("old job cleanup", exc)
    local_threshold = (datetime.datetime.utcnow() - datetime.timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
    with _sync_db_lock:
        with get_sync_connection() as conn:
            cursor = conn.cursor()
            # Find old anonymous job ids
            cursor.execute(
                """
                SELECT job_id FROM active_jobs
                WHERE is_authenticated = 0 AND created_at < ?
                """,
                (local_threshold,),
            )
            old_jobs = [row[0] for row in cursor.fetchall()]
            if not old_jobs:
                return 0

            placeholders = ",".join("?" for _ in old_jobs)
            cursor.execute(f"DELETE FROM temp_leads WHERE job_id IN ({placeholders})", old_jobs)
            cursor.execute(f"DELETE FROM active_jobs WHERE job_id IN ({placeholders})", old_jobs)
            conn.commit()
            return len(old_jobs)


def clean_mock_jobs_sync() -> int:
    """
    Purges fake/mock test jobs and associated logs and leads from SQLite.
    Target patterns: job_test_%, job_sync_test_%, job_stream_%, job_running_%, job_download_%, or client.alex@gmail.com.
    """
    patterns = [
        "job_test_%",
        "job_sync_test_%",
        "job_stream_%",
        "job_running_%",
        "job_download_%",
    ]
    with _sync_db_lock:
        with get_sync_connection() as conn:
            cursor = conn.cursor()
            clauses = " OR ".join(["job_id LIKE ?"] * len(patterns))
            params = list(patterns)

            cursor.execute(
                f"""
                SELECT job_id FROM active_jobs
                WHERE {clauses} OR user_email = 'client.alex@gmail.com'
                """,
                params,
            )
            mock_job_ids = [row[0] for row in cursor.fetchall()]
            if not mock_job_ids:
                return 0

            placeholders = ",".join("?" for _ in mock_job_ids)
            cursor.execute(f"DELETE FROM job_logs WHERE job_id IN ({placeholders})", mock_job_ids)
            cursor.execute(f"DELETE FROM temp_leads WHERE job_id IN ({placeholders})", mock_job_ids)
            cursor.execute(f"DELETE FROM active_jobs WHERE job_id IN ({placeholders})", mock_job_ids)
            conn.commit()
            return len(mock_job_ids)


# ============================================================================
# Custom Proxies, Admin Bootstrap Settings, & Per-Job Proxy Audit
# ============================================================================

def _sanitize_proxy_text(text: str, max_len: int = 120) -> str:
    import re
    cleaned = re.sub(r"//[^@\s]+@", "//***@", str(text or ""))
    cleaned = re.sub(r"([a-zA-Z0-9._-]+):([^@\s]+)@(\d+\.\d+\.\d+\.\d+)", r"***@\3", cleaned)
    return cleaned[:max_len]


def get_custom_proxies_sync() -> List[str]:
    """Returns persisted custom proxy URLs from SQLite."""
    try:
        with get_sync_connection() as conn:
            rows = conn.execute("SELECT proxy_url FROM custom_proxies ORDER BY id ASC").fetchall()
            return [str(r["proxy_url"]) for r in rows if r["proxy_url"]]
    except Exception as exc:
        print(f"[TempStore] get_custom_proxies_sync error: {exc}", flush=True)
        return []


async def get_custom_proxies() -> List[str]:
    return await asyncio.to_thread(get_custom_proxies_sync)


def set_custom_proxies_sync(proxies: List[str]) -> None:
    """Replaces persisted custom proxy URLs in SQLite."""
    cleaned = [str(p).strip() for p in (proxies or []) if str(p).strip()]
    with _sync_db_lock:
        with get_sync_connection() as conn:
            conn.execute("DELETE FROM custom_proxies")
            if cleaned:
                conn.executemany(
                    "INSERT OR IGNORE INTO custom_proxies (proxy_url) VALUES (?)",
                    [(p,) for p in cleaned],
                )
            conn.commit()


async def set_custom_proxies(proxies: List[str]) -> None:
    await asyncio.to_thread(set_custom_proxies_sync, proxies)


def get_admin_password_hash_sync() -> Optional[str]:
    """Returns the one-time bootstrapped admin password hash if configured."""
    try:
        with get_sync_connection() as conn:
            row = conn.execute(
                "SELECT value FROM app_settings WHERE key = 'admin_password_hash'"
            ).fetchone()
            return str(row["value"]) if row and row["value"] else None
    except Exception:
        return None


def set_admin_password_hash_once_sync(password_hash: str) -> bool:
    """Stores the admin password hash once; returns False if already set."""
    if not password_hash:
        return False
    with _sync_db_lock:
        with get_sync_connection() as conn:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO app_settings (key, value, updated_at) VALUES ('admin_password_hash', ?, CURRENT_TIMESTAMP)",
                (password_hash,),
            )
            conn.commit()
            return cursor.rowcount > 0


def record_job_proxy_event_sync(
    job_id: Optional[str],
    proxy_id: str,
    label: str,
    mode: str = "proxy",
    ok: bool = True,
    blocked: bool = False,
    reason: Optional[str] = None,
) -> None:
    """Records per-job proxy usage and block/failure audit statistics."""
    if not job_id:
        return
    clean_mode = "direct" if mode == "direct" else "proxy"
    clean_label = _sanitize_proxy_text(label or "unknown", max_len=80)
    bucket_key = "direct_server_ip" if clean_mode == "direct" else clean_label
    now = _iso_now()
    sanitized_reason = _sanitize_proxy_text(reason, max_len=120) if reason else None

    try:
        with _sync_db_lock:
            with get_sync_connection() as conn:
                row = conn.execute(
                    """
                    SELECT requests, successes, failures, blocked, block_reasons
                    FROM job_proxy_stats
                    WHERE job_id = ? AND bucket_key = ?
                    """,
                    (job_id, bucket_key),
                ).fetchone()

                if row:
                    requests_cnt = int(row["requests"] or 0) + 1
                    successes_cnt = int(row["successes"] or 0) + (1 if ok else 0)
                    failures_cnt = int(row["failures"] or 0) + (0 if ok else 1)
                    is_blocked = 1 if (row["blocked"] or blocked) else 0
                    try:
                        reasons = json.loads(row["block_reasons"] or "[]")
                        if not isinstance(reasons, list):
                            reasons = []
                    except Exception:
                        reasons = []
                else:
                    requests_cnt = 1
                    successes_cnt = 1 if ok else 0
                    failures_cnt = 0 if ok else 1
                    is_blocked = 1 if blocked else 0
                    reasons = []

                if sanitized_reason and sanitized_reason not in reasons and len(reasons) < 3:
                    reasons.append(sanitized_reason)

                conn.execute(
                    """
                    INSERT INTO job_proxy_stats (
                        job_id, bucket_key, proxy_id, label, mode,
                        requests, successes, failures, blocked, block_reasons, last_used_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(job_id, bucket_key) DO UPDATE SET
                        proxy_id = excluded.proxy_id,
                        label = excluded.label,
                        mode = excluded.mode,
                        requests = excluded.requests,
                        successes = excluded.successes,
                        failures = excluded.failures,
                        blocked = excluded.blocked,
                        block_reasons = excluded.block_reasons,
                        last_used_at = excluded.last_used_at
                    """,
                    (
                        job_id,
                        bucket_key,
                        str(proxy_id or bucket_key),
                        clean_label,
                        clean_mode,
                        requests_cnt,
                        successes_cnt,
                        failures_cnt,
                        is_blocked,
                        json.dumps(reasons, ensure_ascii=False),
                        now,
                    ),
                )
                conn.commit()
    except Exception as exc:
        print(f"[TempStore] record_job_proxy_event_sync error: {exc}", flush=True)


async def record_job_proxy_event(
    job_id: Optional[str],
    proxy_id: str,
    label: str,
    mode: str = "proxy",
    ok: bool = True,
    blocked: bool = False,
    reason: Optional[str] = None,
) -> None:
    await asyncio.to_thread(
        record_job_proxy_event_sync,
        job_id,
        proxy_id,
        label,
        mode,
        ok,
        blocked,
        reason,
    )


def get_job_proxy_stats_sync(job_id: str) -> Dict[str, Any]:
    """Returns used/blocked proxy entries and summary for a job."""
    entries: List[Dict[str, Any]] = []
    try:
        with get_sync_connection() as conn:
            rows = conn.execute(
                """
                SELECT proxy_id, label, mode, requests, successes, failures, blocked, block_reasons, last_used_at
                FROM job_proxy_stats
                WHERE job_id = ?
                ORDER BY blocked DESC, requests DESC
                """,
                (job_id,),
            ).fetchall()
            for r in rows:
                try:
                    reasons = json.loads(r["block_reasons"] or "[]")
                    if not isinstance(reasons, list):
                        reasons = []
                except Exception:
                    reasons = []
                entries.append(
                    {
                        "proxy_id": r["proxy_id"],
                        "label": r["label"],
                        "mode": r["mode"],
                        "requests": int(r["requests"] or 0),
                        "successes": int(r["successes"] or 0),
                        "failures": int(r["failures"] or 0),
                        "blocked": bool(r["blocked"]),
                        "block_reasons": reasons,
                        "last_used_at": r["last_used_at"],
                    }
                )
    except Exception as exc:
        print(f"[TempStore] get_job_proxy_stats_sync error: {exc}", flush=True)

    proxy_entries = [e for e in entries if e["mode"] == "proxy"]
    blocked_entries = [e for e in entries if e["blocked"]]
    blocked_proxies = [e for e in blocked_entries if e["mode"] == "proxy"]
    direct_entry = next((e for e in entries if e["mode"] == "direct"), None)

    summary = {
        "total_requests": sum(e["requests"] for e in entries),
        "total_successes": sum(e["successes"] for e in entries),
        "total_failures": sum(e["failures"] for e in entries),
        "used_count": len(proxy_entries),
        "blocked_count": len(blocked_proxies),
        "direct_requests": direct_entry["requests"] if direct_entry else 0,
        "used_labels": [e["label"] for e in proxy_entries[:10]],
        "blocked_labels": [e["label"] for e in blocked_proxies[:10]],
    }
    return {
        "used_proxies": entries,
        "blocked_proxies": blocked_entries,
        "summary": summary,
    }


async def get_job_proxy_stats(job_id: str) -> Dict[str, Any]:
    return await asyncio.to_thread(get_job_proxy_stats_sync, job_id)


def get_job_proxy_summary_sync(job_id: str) -> Dict[str, Any]:
    """Returns only the summary dict for a job's proxy usage."""
    return get_job_proxy_stats_sync(job_id)["summary"]


async def get_job_proxy_summary(job_id: str) -> Dict[str, Any]:
    return await asyncio.to_thread(get_job_proxy_summary_sync, job_id)


DEFAULT_SITE_CONTENT: Dict[str, Any] = {
    "show_about_section": True,
    "show_footer": True,
    "show_about_page": True,
    "show_contact_page": True,
    "about_tool_title": "About This Tool",
    "about_tool_summary": (
        "LeadPulse Harvester helps you find real local business leads in seconds without manual copy-pasting. "
        "Just describe the businesses and city you want in plain English — and it builds a clean, ready-to-use contact list."
    ),
    "about_tool_sources": (
        "Where the data comes from: Public business listings on Google Maps (name, category, phone, address, rating, reviews, website), "
        "plus public contact pages on each business's official website for emails and social links."
    ),
    "about_tool_examples": (
        "Roofing contractors in Austin, TX 100 leads\n"
        "Plumbers in Dallas rating below 4.0\n"
        "Dentists in Miami under 20 reviews\n"
        "Cafes in Brooklyn without website\n"
        "B2B lead generation agencies in East London"
    ),
    "about_tool_features": (
        "Plain-English Search — Type what you need naturally, no filters or code required\n"
        "Low Rating & Low Review Finder — Just write \"rating below 4.0\" or \"under 20 reviews\" to find businesses that need help\n"
        "Public Email & Social Finder — Checks business websites for public emails, Facebook, Instagram & LinkedIn\n"
        "Website Status & CMS Detection — See if a business has no website, social only, or runs WordPress/Shopify/Wix\n"
        "One-Click Export — Download clean CSV, JSON, or Excel (XLSX) spreadsheets anytime\n"
        "Saved Search History — View or re-download your past lead searches directly from the dashboard"
    ),
    "about_page_title": "About LeadPulse Harvester",
    "about_page_body": (
        "LeadPulse Harvester is built for agencies, freelancers, and sales teams who need accurate local business leads fast. "
        "Instead of spending hours clicking through map listings and opening websites one by one, you simply enter a plain-English request "
        "and receive a clean, verified contact sheet ready for outreach."
    ),
    "contact_page_title": "Contact Us",
    "contact_page_intro": "Have a question, need higher daily lead limits, or want custom agency support? Reach out anytime.",
    "contact_email": "support@leadpulseharvester.com",
    "contact_phone": "",
    "contact_whatsapp": "",
    "contact_address": "Remote / Global Support",
    "footer_tagline": "LeadPulse Harvester — Fast, accurate local business leads in plain English.",

    # ---- Site-wide branding -------------------------------------------------
    "brand_name": "LeadPulse",
    "site_tagline": "Google Maps lead generation, website scans and SEO audits.",

    # ---- Landing page: navigation ------------------------------------------
    "nav_how_it_works": "How it works",
    "nav_features": "Features",
    "nav_pricing": "Pricing",
    "nav_seo_check": "Free SEO check",
    "nav_login": "Log in",
    "nav_signup": "Create account",

    # ---- Landing page: hero -------------------------------------------------
    "hero_headline": "Find local businesses worth pitching",
    "hero_subhead": (
        "LeadPulse scans local businesses, drops the ones that already have everything, and "
        "shows you exactly who to contact — with verified emails, missing websites and "
        "websites that need work."
    ),
    "hero_cta_primary": "Get started",
    "hero_cta_secondary": "How it works",
    "hero_free_leads": "25 free leads",
    "hero_note_1": "No account needed",
    "hero_note_2": "No card",
    "hero_pricing_link": "See pricing",

    # ---- Landing page: sample run + metrics ---------------------------------
    "sample_leads_total": "1,248",
    "sample_no_website": "386",
    "sample_emails_found": "642",
    "sample_accuracy": "88%",
    "sample_accuracy_note": "No-website accuracy (410 of 464)",
    "sample_caption": "Sample run — 1,248 leads from a single search. Your results depend on your market.",

    # ---- Landing page: trust strip + problem cards --------------------------
    "trust_strip": "Built for agencies finding local clients",
    "industries": "Plumbers\nDentists\nRoofers\nCleaners\nElectricians\nHeating & cooling\nLawyers\nAccountants\nGyms\nFlorists\nPharmacies\nRestaurants",
    "problem_title": "Manual lead hunting stopped working",
    "problem_card_1_title": "Maps digging eats your day",
    "problem_card_1_body": "Opening business after business on Google Maps, checking for a website, hunting for an email — hours gone for a handful of leads.",
    "problem_card_2_title": "Most lists are stale",
    "problem_card_2_body": "Bought lead lists go out of date fast. Numbers change, businesses close, websites appear — and you pitch the wrong door.",
    "problem_card_3_title": "No proof to pitch with",
    "problem_card_3_body": "Without a real score and a real report, your outreach is just another cold email asking for trust.",

    # ---- Landing page: closing CTA ------------------------------------------
    "cta_title": "Start harvesting leads today",
    "cta_body": "Create a free account and get 100 credits (100 leads). 1 credit = 1 lead. No card required.",
    "cta_button": "Create free account",

    # ---- Footer -------------------------------------------------------------
    "footer_copyright": "© 2026 LeadPulse",
    "footer_contact_label": "Contact Us",
    "footer_terms_label": "Terms of Service",
    "footer_privacy_label": "Privacy Policy",
    "terms_body": "LeadPulse provides business discovery, publicly listed contact enrichment, and technical website SEO auditing tools for agencies and B2B consultants. Users agree to comply with applicable local outreach and data protection regulations.",
    "privacy_body": "LeadPulse processes public business directory signals and publicly accessible HTML metadata on demand. Account details and saved workspace runs remain private to your workspace.",

    # ---- How it works (3 steps) ---------------------------------------------
    "how_title": "How LeadPulse works.",
    "how_step_1_title": "Describe who you want",
    "how_step_1_body": "Just type a simple sentence in plain English — who you want, where they are, and what matters to you.",
    "how_step_2_title": "LeadPulse checks every site",
    "how_step_2_body": "We collect matching businesses from Google Maps, visit their real websites, and verify every detail before it reaches your list.",
    "how_step_3_title": "Export and win the client",
    "how_step_3_body": "Download a clean spreadsheet ready for outreach, or send a branded SEO report showing the business exactly what to fix.",

    # ---- Features (5 pinned steps) ------------------------------------------
    "feature_step_1_title": "No-website businesses, ready to pitch",
    "feature_step_1_body": "Find real local businesses that still do not have a website of their own — the easiest prospects to sell a new site to.",
    "feature_step_1_bullets": "Checks whether a listed link is a real business site or just a social page\nFilters out third-party directories so you never waste time on dead leads\nMarks social-only businesses clearly for fast outreach",
    "feature_step_2_title": "Verified emails from real websites",
    "feature_step_2_body": "Collect working business email addresses straight from the company’s own website instead of guessing or buying stale lists.",
    "feature_step_2_bullets": "Visits Contact, About, and team pages automatically to find real emails\nBlocks directory, helpdesk, and spam-trap addresses before export\nWhen you ask for verified emails, only leads with a confirmed email appear",
    "feature_step_3_title": "Instant 0–100 SEO health score",
    "feature_step_3_body": "Spot weak, slow, or outdated business websites at a glance so you know who needs help most and what to pitch first.",
    "feature_step_3_bullets": "Gives every website a clear 0–100 health score and pitch priority\nLists missing page titles, broken links, and security issues clearly\nLoads Google PageSpeed and site authority on demand for any lead",
    "feature_step_4_title": "White-label reports and exports",
    "feature_step_4_body": "Turn any audit into a branded client PDF (your agency name & colors), or download clean spreadsheets ready for your team.",
    "feature_step_4_bullets": "Add your own agency name and brand colors to every PDF report\nExport CSV, JSON, or a 3-sheet Excel workbook in a single click\nEvery Excel report sorts website fixes from most urgent to minor",
    "feature_step_5_title": "AI custom prompts",
    "feature_step_5_body": "Type any condition in plain English: 'restaurants that sell avocado online', 'agencies that do UK visa processing'. LeadPulse reads each website, confirms the match, and shows the evidence. Uncertain hits are kept as bonus leads, not counted toward your limit.",
    "feature_step_5_bullets": "Checks store catalogs, menus, and service pages automatically\nMatches yes-and-no rules together, like online delivery with no table booking\nShows the exact website link and quote that proved every match",

    # ---- Editable Images (empty = keep default built-in image) --------------
    "brand_logo_url": "",
    "cta_image_url": "",
    "contact_hero_image_url": "",
    "how_step_1_image_url": "",
    "how_step_2_image_url": "",
    "how_step_3_image_url": "",
    "feature_step_1_image_url": "",
    "feature_step_2_image_url": "",
    "feature_step_3_image_url": "",
    "feature_step_4_image_url": "",
    "feature_step_5_image_url": "",

    # ---- Pricing page -------------------------------------------------------
    "pricing_title": "Simple monthly pricing. Scale as you grow.",
    "pricing_intro": "Pick a plan that fits your pipeline. Every plan is measured in credits — 1 credit = 1 lead. We email your invoice right away; your workspace activates within 1–2 hours of payment.",
    "plan_starter_name": "Starter",
    "plan_starter_tagline": "For solo operators testing the waters.",
    "plan_starter_price": "$19",
    "plan_starter_period": "/ month",
    "plan_starter_credits": "5,000 credits / month",
    "plan_starter_features": "Google Maps lead extraction\nEmails & phone numbers\nBasic website scan\nCSV export\nBranded PDF reports (your agency name & colors)\nDuplicate & junk filtering\nEmail support",
    "plan_starter_cta": "Choose Starter",
    "plan_pro_name": "Pro",
    "plan_pro_tagline": "For freelancers who pitch every week.",
    "plan_pro_price": "$39",
    "plan_pro_period": "/ month",
    "plan_pro_credits": "15,000 credits / month",
    "plan_pro_badge": "Most popular",
    "plan_pro_features": "Everything in Starter\nDeep website & CMS scanner\nPublic website email finder\nAutomated SEO health scoring\nFormatted Excel & ready-to-send report templates\nPriority email support",
    "plan_pro_cta": "Choose Pro",
    "plan_premium_name": "Premium",
    "plan_premium_tagline": "For agencies running several clients.",
    "plan_premium_price": "$79",
    "plan_premium_period": "/ month",
    "plan_premium_credits": "Unlimited credits (fair use)",
    "plan_premium_features": "Everything in Pro\n3 team seats included\nPriority workers & faster runs\nCustom export templates\nDedicated onboarding call\nInvoice & VAT-ready receipts",
    "plan_premium_cta": "Choose Premium",
    "onetime_title": "Prefer to pay once? Own it for good.",
    "onetime_body": "A single payment of $300 unlocks every Premium feature and includes 12 months of updates — no monthly billing, and no renewal until you decide to.",
    "onetime_price": "$300",
    "onetime_badge": "ONE-TIME ACCESS",
    "onetime_cta": "Buy once — $300",

    # ---- Contact page -------------------------------------------------------
    "contact_email": "",
    "contact_info_email": "info@empwr3d.io",
    "contact_hero_title": "Built for agencies that pitch with real proof.",
    "contact_hero_body": "LeadPulse helps web agencies, local SEO specialists, and B2B consultants discover qualified local businesses directly from live Google Maps signals, enrich public contact details, and generate client-ready white-label SEO audit reports in minutes.",
}


def get_site_content_sync() -> Dict[str, Any]:
    """Returns the customizable site content & visibility settings from SQLite app_settings."""
    init_db_sync()
    merged = dict(DEFAULT_SITE_CONTENT)
    try:
        with _sync_db_lock:
            with get_sync_connection() as conn:
                row = conn.execute(
                    "SELECT value FROM app_settings WHERE key = 'site_content'"
                ).fetchone()
                if row and row[0]:
                    saved = json.loads(row[0])
                    if isinstance(saved, dict):
                        for k, v in saved.items():
                            if k in merged:
                                merged[k] = v
    except Exception as exc:
        print(f"[TempStore] get_site_content_sync error: {exc}", flush=True)
    return merged


def set_site_content_sync(updates: Dict[str, Any]) -> Dict[str, Any]:
    """Saves customizable site content & visibility settings to SQLite app_settings."""
    init_db_sync()
    current = get_site_content_sync()
    for k, default_val in DEFAULT_SITE_CONTENT.items():
        if k in updates:
            if isinstance(default_val, bool):
                current[k] = bool(updates[k])
            else:
                current[k] = str(updates[k] if updates[k] is not None else "")
    with _sync_db_lock:
        with get_sync_connection() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES ('site_content', ?, CURRENT_TIMESTAMP)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (json.dumps(current, ensure_ascii=False),),
            )
            conn.commit()
    return current


# ---------------------------------------------------------------------------
# Sensitive Tool Controls & Secrets Vault (Protected by Separate Password)
# ---------------------------------------------------------------------------

DEFAULT_TOOL_SETTINGS: Dict[str, Any] = {
    "maintenance_mode": False,
    "maintenance_message": "LeadPulse is currently undergoing scheduled maintenance. Please check back shortly.",
    "allow_new_signups": True,
    "allow_guest_scraping": True,
    "signup_bonus_credits": 100,
    "anonymous_lead_limit": 25,
    "max_leads_per_job": 500,
    "custom_seo_audit_cost": 0,
    "enable_website_intelligence": True,
    "enable_seo_audit": True,
    "enable_dodo_checkout": True,
    "seo_bulk_max_pages": 6,
    "seo_deep_max_pages": 20,
    "website_workers": 10,
    "plan_starter_credits_num": 5000,
    "plan_pro_credits_num": 15000,
    "plan_premium_credits_num": 100000,
    "plan_onetime_credits_num": 100000,
    "notify_on_payment_request": True,
    "notify_on_contact": True,
    "telegram_chat_ids": "",
    "email_provider": "auto",
    "gmail_sender_email": "ibrahim009.developer@gmail.com",
    "gmail_sender_name": "LeadPulse",
    "notification_from_email": "LeadPulse <onboarding@resend.dev>",
    "notification_to_emails": "ibrahimshakeshuvo100@gmail.com",
    "send_welcome_email": True,
    "welcome_reply_to_email": "ibrahim009.developer@gmail.com",
    "admin_2fa_enabled": True,
    "sensitive_2fa_enabled": True,
    "admin_2fa_email": "ibrahimshakeshuvo100@gmail.com",
    "stripe_enabled": False,
    "stripe_mode": "test",
    "stripe_publishable_key": "",
    "stripe_price_starter": "",
    "stripe_price_pro": "",
    "stripe_price_premium": "",
}

MANAGED_SECRET_KEYS: List[str] = [
    "TELEGRAM_BOT_TOKEN",
    "GMAIL_APP_PASSWORD",
    "RESEND_API_KEY",
    "STRIPE_SECRET_KEY",
    "STRIPE_WEBHOOK_SECRET",
    "GROQ_API_KEYS",
    "GEMINI_API_KEYS",
    "OPENROUTER_API_KEY",
    "SAMBANOVA_API_KEY",
    "CLOUDFLARE_API_TOKEN",
    "CLOUDFLARE_ACCOUNT_ID",
    "COHERE_API_KEY",
    "PAGESPEED_API_KEY",
    "OPEN_PAGERANK_API_KEY",
    "DODO_PAYMENTS_API_KEY",
]


def get_tool_settings_sync() -> Dict[str, Any]:
    """Returns live tool control settings from SQLite app_settings."""
    init_db_sync()
    merged = dict(DEFAULT_TOOL_SETTINGS)
    try:
        with _sync_db_lock:
            with get_sync_connection() as conn:
                row = conn.execute(
                    "SELECT value FROM app_settings WHERE key = 'tool_settings'"
                ).fetchone()
                if row and row[0]:
                    saved = json.loads(row[0])
                    if isinstance(saved, dict):
                        for k, v in saved.items():
                            if k in merged:
                                merged[k] = v
    except Exception as exc:
        print(f"[TempStore] get_tool_settings_sync error: {exc}", flush=True)
    return merged


def set_tool_settings_sync(updates: Dict[str, Any]) -> Dict[str, Any]:
    """Saves live tool control settings to SQLite app_settings with strict type coercion."""
    init_db_sync()
    current = get_tool_settings_sync()
    for k, default_val in DEFAULT_TOOL_SETTINGS.items():
        if k not in updates:
            continue
        raw_val = updates[k]
        if isinstance(default_val, bool):
            current[k] = bool(raw_val)
        elif isinstance(default_val, int):
            try:
                num = int(raw_val)
            except (TypeError, ValueError):
                continue
            if k in {"signup_bonus_credits", "anonymous_lead_limit", "custom_seo_audit_cost"}:
                num = max(0, min(num, 1_000_000))
            elif k == "max_leads_per_job":
                num = max(1, min(num, 100_000))
            elif k in {"seo_bulk_max_pages", "seo_deep_max_pages"}:
                num = max(1, min(num, 50))
            elif k == "website_workers":
                num = max(1, min(num, 30))
            else:
                num = max(0, min(num, 10_000_000))
            current[k] = num
        else:
            current[k] = str(raw_val if raw_val is not None else "").strip()
    with _sync_db_lock:
        with get_sync_connection() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES ('tool_settings', ?, CURRENT_TIMESTAMP)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (json.dumps(current, ensure_ascii=False),),
            )
            conn.commit()
    return current


def get_sensitive_password_hash_sync() -> Optional[str]:
    """Returns stored PBKDF2 hash for the separate Sensitive Vault password, if set."""
    init_db_sync()
    try:
        with _sync_db_lock:
            with get_sync_connection() as conn:
                row = conn.execute(
                    "SELECT value FROM app_settings WHERE key = 'sensitive_password_hash'"
                ).fetchone()
                return str(row[0]).strip() if row and row[0] else None
    except Exception:
        return None


def set_sensitive_password_hash_sync(pw_hash: str) -> None:
    """Stores or rotates the separate Sensitive Vault password hash."""
    init_db_sync()
    with _sync_db_lock:
        with get_sync_connection() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES ('sensitive_password_hash', ?, CURRENT_TIMESTAMP)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (pw_hash,),
            )
            conn.commit()


def get_secret_overrides_sync() -> Dict[str, str]:
    """Returns decrypted API key overrides from SQLite app_settings (stored encrypted at rest)."""
    from backend import vault_crypto

    init_db_sync()
    try:
        with _sync_db_lock:
            with get_sync_connection() as conn:
                row = conn.execute(
                    "SELECT value FROM app_settings WHERE key = 'secret_overrides'"
                ).fetchone()
                if row and row[0]:
                    parsed = json.loads(row[0])
                    if isinstance(parsed, dict):
                        decrypted: Dict[str, str] = {}
                        for k, v in parsed.items():
                            if k in MANAGED_SECRET_KEYS and isinstance(v, str) and v.strip():
                                plain = vault_crypto.decrypt_secret(v)
                                if plain:
                                    decrypted[k] = plain
                        return decrypted
    except Exception as exc:
        print(f"[TempStore] get_secret_overrides_sync error: {exc}", flush=True)
    return {}


def set_secret_overrides_sync(updates: Dict[str, Any]) -> Dict[str, str]:
    """Encrypts and persists API key overrides in SQLite app_settings and applies them to os.environ."""
    from backend import vault_crypto

    init_db_sync()
    current = get_secret_overrides_sync()
    for key in MANAGED_SECRET_KEYS:
        if key not in updates:
            continue
        val = str(updates[key] or "").strip()
        if val == "__CLEAR__":
            current.pop(key, None)
            os.environ.pop(key, None)
        elif val:
            current[key] = val
            os.environ[key] = val

    encrypted_blob = {k: vault_crypto.encrypt_secret(v) for k, v in current.items() if v}
    with _sync_db_lock:
        with get_sync_connection() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES ('secret_overrides', ?, CURRENT_TIMESTAMP)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (json.dumps(encrypted_blob, ensure_ascii=False),),
            )
            conn.commit()
    return current


def apply_secret_overrides_to_env_sync() -> None:
    """Applies any admin-saved API key overrides into os.environ on startup."""
    overrides = get_secret_overrides_sync()
    for key, val in overrides.items():
        if val:
            os.environ[key] = val


def get_masked_secrets_status_sync() -> List[Dict[str, Any]]:
    """Returns safe masked status of managed API keys (never returns raw secret values)."""
    overrides = get_secret_overrides_sync()
    items: List[Dict[str, Any]] = []
    for key in MANAGED_SECRET_KEYS:
        effective = (os.getenv(key) or "").strip()
        configured = bool(effective)
        masked = ""
        if configured:
            tail = effective[-4:] if len(effective) >= 6 else "****"
            masked = f"••••{tail}"
        items.append(
            {
                "key": key,
                "configured": configured,
                "encrypted": key in overrides,
                "source": "vault" if key in overrides else ("env" if configured else "unset"),
                "masked": masked,
            }
        )
    return items


def purge_user_data_sync(email: str, user_uid: str) -> Dict[str, int]:
    """
    Permanently deletes all scraping jobs/runs, scraped leads, job logs,
    quotas, payments, and system logs associated with a user across both
    Supabase and local SQLite.
    """
    clean_email = (email or "").strip().lower()
    clean_uid = (user_uid or "").strip()
    job_ids: List[str] = []
    jobs_deleted = 0
    leads_deleted = 0
    logs_deleted = 0

    client = _cloud_client()
    if client:
        try:
            if clean_uid:
                jresp = (
                    client.table("app_jobs")
                    .select("job_id")
                    .eq("session_owner", clean_uid)
                    .limit(2000)
                    .execute()
                )
                for r in (jresp.data or []):
                    jid = str(r.get("job_id") or "").strip()
                    if jid and jid not in job_ids:
                        job_ids.append(jid)
            # Delete leads & job_logs for those jobs in Supabase
            for jid in job_ids:
                try:
                    lresp = client.table("app_leads").delete().eq("job_id", jid).execute()
                    leads_deleted += len(lresp.data or [])
                except Exception:
                    pass
                try:
                    jlresp = client.table("job_logs").delete().eq("job_id", jid).execute()
                    logs_deleted += len(jlresp.data or [])
                except Exception:
                    pass
            if clean_uid:
                try:
                    dresp = client.table("app_jobs").delete().eq("session_owner", clean_uid).execute()
                    jobs_deleted += len(dresp.data or [])
                except Exception:
                    pass
            # Delete system_logs referencing email or user_uid in Supabase
            for needle in [clean_email, clean_uid]:
                if not needle:
                    continue
                try:
                    slresp = client.table("system_logs").delete().ilike("message", f"%{needle}%").execute()
                    logs_deleted += len(slresp.data or [])
                except Exception:
                    pass
                try:
                    client.table("payments").delete().eq("user_id", needle).execute()
                except Exception:
                    pass
        except Exception as exc:
            _cloud_error("user data purge", exc)

    # Local SQLite purge
    init_db_sync()
    with _sync_db_lock:
        with get_sync_connection() as conn:
            cur = conn.cursor()
            rows = cur.execute(
                "SELECT job_id FROM active_jobs WHERE session_owner IN (?, ?)",
                (clean_uid, clean_email),
            ).fetchall()
            for r in rows:
                jid = str(r["job_id"] if isinstance(r, dict) else r[0]).strip()
                if jid and jid not in job_ids:
                    job_ids.append(jid)

            if job_ids:
                placeholders = ",".join("?" for _ in job_ids)
                cur_l = cur.execute(f"DELETE FROM temp_leads WHERE job_id IN ({placeholders})", job_ids)
                leads_deleted = max(leads_deleted, cur_l.rowcount or 0)
                cur_jl = cur.execute(f"DELETE FROM job_logs WHERE job_id IN ({placeholders})", job_ids)
                logs_deleted += cur_jl.rowcount or 0
                cur.execute(f"DELETE FROM job_proxy_stats WHERE job_id IN ({placeholders})", job_ids)

            cur_j = cur.execute(
                "DELETE FROM active_jobs WHERE session_owner IN (?, ?)",
                (clean_uid, clean_email),
            )
            jobs_deleted = max(jobs_deleted, cur_j.rowcount or 0)
            cur.execute(
                "DELETE FROM owner_daily_quotas WHERE session_owner IN (?, ?)",
                (clean_uid, clean_email),
            )
            if clean_email:
                cur_sl1 = cur.execute(
                    "DELETE FROM system_logs WHERE LOWER(message) LIKE ?",
                    (f"%{clean_email}%",),
                )
                logs_deleted += cur_sl1.rowcount or 0
            if clean_uid:
                cur_sl2 = cur.execute(
                    "DELETE FROM system_logs WHERE message LIKE ?",
                    (f"%{clean_uid}%",),
                )
                logs_deleted += cur_sl2.rowcount or 0
            conn.commit()

    return {
        "jobs_deleted": int(jobs_deleted),
        "leads_deleted": int(leads_deleted),
        "logs_deleted": int(logs_deleted),
    }


# Ensure tables and migrations exist on load
try:
    init_db_sync()
    clean_mock_jobs_sync()
    apply_secret_overrides_to_env_sync()
except Exception:
    pass

