"""
Persistent user store for LeadPulse.

Primary storage: Supabase table `public.app_users` (service-role access only).
Fallback / local mirror: SQLite `data/users.db`.

Every write is mirrored to SQLite so the app keeps working when Supabase is
temporarily unreachable. When Supabase is reachable it is treated as the source
of truth for reads.

Passwords are never stored in plain text. New passwords use PBKDF2-HMAC-SHA256
with a random salt. Legacy SHA-256 hashes are accepted once and upgraded on the
next successful login.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from config import SUPABASE_KEY, SUPABASE_URL

DB_PATH = os.getenv(
    "USER_DB_PATH",
    os.path.join(os.path.dirname(__file__), "..", "data", "users.db"),
)

_PBKDF2_ITERATIONS = 260_000
_SESSION_DAYS = 30
_ADMIN_SESSION_DAYS = 7
_CLOUD_TTL_SECONDS = 60

_db_lock = threading.RLock()
_cloud_lock = threading.RLock()
_cloud_client = None
_cloud_state: Dict[str, Any] = {
    "checked_at": 0.0,
    "ok": False,
    "error": None,
}


# ---------------------------------------------------------------------------
# SQLite helpers
# ---------------------------------------------------------------------------

def _conn() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=15)
    c.row_factory = sqlite3.Row
    return c


def _utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat()


def init_db() -> None:
    """Creates the local schema and migrates the old `users` table once."""
    with _db_lock, _conn() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS app_users (
                id TEXT PRIMARY KEY,
                name TEXT,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                approved INTEGER NOT NULL DEFAULT 0,
                daily_limit INTEGER NOT NULL DEFAULT 200,
                approval_requested INTEGER NOT NULL DEFAULT 0,
                created_at TEXT,
                updated_at TEXT,
                last_login_at TEXT
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                subject TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                created_at TEXT,
                expires_at TEXT
            )
            """
        )
        c.execute("CREATE INDEX IF NOT EXISTS idx_sessions_subject ON sessions(subject)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_sessions_expiry ON sessions(expires_at)")
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT
            )
            """
        )

        # Migrate the legacy users table (old sha256 hashes) if it exists.
        legacy_exists = c.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='users'"
        ).fetchone()
        if legacy_exists:
            already = c.execute("SELECT COUNT(*) AS n FROM app_users").fetchone()["n"]
            if not already:
                rows = c.execute("SELECT * FROM users").fetchall()
                for r in rows:
                    email = (r["email"] or "").strip().lower()
                    if not email:
                        continue
                    c.execute(
                        """
                        INSERT OR IGNORE INTO app_users
                            (id, name, email, password_hash, approved, daily_limit,
                             approval_requested, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            f"legacy_{r['id']}",
                            r["name"] or email.split("@")[0],
                            email,
                            r["password_hash"],
                            1 if r["approved"] else 0,
                            int(r["daily_limit"] or 200),
                            0 if r["approved"] else 1,
                            r["created_at"] or _utc_now(),
                            _utc_now(),
                        ),
                    )
        c.commit()

    # Migrate the earlier JSON-only store as well.
    _migrate_legacy_json()


def _migrate_legacy_json() -> None:
    path = os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "users.json")
    if not os.path.exists(path):
        return
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return
    if not isinstance(data, dict):
        return

    with _db_lock, _conn() as c:
        for email, row in data.items():
            if not isinstance(row, dict):
                continue
            email = (row.get("email") or email or "").strip().lower()
            password_hash = row.get("password_hash")
            if not email or not password_hash:
                continue
            if c.execute("SELECT 1 FROM app_users WHERE email = ?", (email,)).fetchone():
                continue
            legacy_id = "legacy_json_" + hashlib.sha256(email.encode()).hexdigest()[:16]
            c.execute(
                """
                INSERT OR IGNORE INTO app_users
                    (id, name, email, password_hash, approved, daily_limit,
                     approval_requested, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    legacy_id,
                    row.get("name") or email.split("@")[0],
                    email,
                    password_hash,
                    1 if row.get("approved") else 0,
                    200,
                    0 if row.get("approved") else 1,
                    row.get("created_at") or _utc_now(),
                    _utc_now(),
                ),
            )
        c.commit()


def _sqlite_get(email: str) -> Optional[Dict[str, Any]]:
    init_db()
    with _db_lock, _conn() as c:
        row = c.execute(
            "SELECT * FROM app_users WHERE email = ?", ((email or "").strip().lower(),)
        ).fetchone()
    return _normalize(dict(row)) if row else None


def _sqlite_get_by_id(user_id: str) -> Optional[Dict[str, Any]]:
    init_db()
    with _db_lock, _conn() as c:
        row = c.execute("SELECT * FROM app_users WHERE id = ?", (str(user_id),)).fetchone()
    return _normalize(dict(row)) if row else None


def _sqlite_upsert(user: Dict[str, Any]) -> None:
    init_db()
    with _db_lock, _conn() as c:
        c.execute(
            """
            INSERT INTO app_users
                (id, name, email, password_hash, approved, daily_limit,
                 approval_requested, created_at, updated_at, last_login_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(email) DO UPDATE SET
                name = excluded.name,
                password_hash = excluded.password_hash,
                approved = excluded.approved,
                daily_limit = excluded.daily_limit,
                approval_requested = excluded.approval_requested,
                updated_at = excluded.updated_at,
                last_login_at = COALESCE(excluded.last_login_at, app_users.last_login_at)
            """,
            (
                user["id"],
                user.get("name") or "",
                user["email"],
                user["password_hash"],
                1 if user.get("approved") else 0,
                int(user.get("daily_limit") or 200),
                1 if user.get("approval_requested") else 0,
                user.get("created_at") or _utc_now(),
                user.get("updated_at") or _utc_now(),
                user.get("last_login_at"),
            ),
        )
        c.commit()


def _sqlite_list(limit: int = 500) -> List[Dict[str, Any]]:
    init_db()
    with _db_lock, _conn() as c:
        rows = c.execute(
            "SELECT * FROM app_users ORDER BY created_at DESC, id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    return [_normalize(dict(r)) for r in rows]


# ---------------------------------------------------------------------------
# Supabase helpers
# ---------------------------------------------------------------------------

def _get_cloud_client():
    global _cloud_client
    if _cloud_client is not None:
        return _cloud_client
    if not SUPABASE_URL or not SUPABASE_KEY:
        return None
    with _cloud_lock:
        if _cloud_client is None:
            from supabase import create_client
            from supabase.lib.client_options import SyncClientOptions
            import httpx

            http_client = httpx.Client(http2=False, timeout=10.0)
            _cloud_client = create_client(
                SUPABASE_URL,
                SUPABASE_KEY,
                options=SyncClientOptions(
                    postgrest_client_timeout=6,
                    httpx_client=http_client,
                ),
            )
    return _cloud_client


def _cloud_ok(force: bool = False) -> bool:
    """Cheap cached health probe so a dead Supabase project never stalls requests."""
    now = time.time()
    with _cloud_lock:
        if not force and (now - _cloud_state["checked_at"]) < _CLOUD_TTL_SECONDS:
            return bool(_cloud_state["ok"])

    client = _get_cloud_client()
    ok = False
    error = None
    if client is not None:
        try:
            client.table("app_users").select("id").limit(1).execute()
            ok = True
        except Exception as exc:  # noqa: BLE001 - report any transport/schema failure
            error = str(exc)[:400]

    with _cloud_lock:
        _cloud_state.update(
            checked_at=now,
            ok=ok,
            error=error,
        )
    if error:
        print(f"[UserStore] Supabase unavailable, using local mirror: {error}", flush=True)
    return ok


def _cloud_query_user(email: str) -> Optional[Dict[str, Any]]:
    client = _get_cloud_client()
    if client is None:
        return None
    resp = (
        client.table("app_users")
        .select("*")
        .eq("email", email.strip().lower())
        .limit(1)
        .execute()
    )
    return _normalize(resp.data[0]) if resp.data else None


def _cloud_insert_user(user: Dict[str, Any]) -> bool:
    client = _get_cloud_client()
    if client is None:
        return False
    client.table("app_users").insert(
        {
            "id": user["id"],
            "name": user.get("name") or "",
            "email": user["email"],
            "password_hash": user["password_hash"],
            "approved": bool(user.get("approved")),
            "daily_limit": int(user.get("daily_limit") or 200),
            "approval_requested": bool(user.get("approval_requested")),
            "created_at": user.get("created_at") or _utc_now(),
            "updated_at": user.get("updated_at") or _utc_now(),
        }
    ).execute()
    return True


def _cloud_update_user(email: str, fields: Dict[str, Any]) -> bool:
    client = _get_cloud_client()
    if client is None:
        return False
    payload = dict(fields)
    payload["updated_at"] = _utc_now()
    client.table("app_users").update(payload).eq(
        "email", email.strip().lower()
    ).execute()
    return True


def _cloud_list_users(limit: int = 500) -> List[Dict[str, Any]]:
    client = _get_cloud_client()
    if client is None:
        return []
    resp = (
        client.table("app_users")
        .select("*")
        .order("created_at", desc=True)
        .limit(int(limit))
        .execute()
    )
    return [_normalize(row) for row in (resp.data or [])]


# ---------------------------------------------------------------------------
# Normalisation / hashing
# ---------------------------------------------------------------------------

def _normalize(row: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(row)
    out["id"] = str(out.get("id") or "")
    out["email"] = (out.get("email") or "").strip().lower()
    out["name"] = out.get("name") or out["email"].split("@")[0]
    out["approved"] = bool(out.get("approved"))
    out["approval_requested"] = bool(out.get("approval_requested"))
    out["daily_limit"] = int(out.get("daily_limit") or 200)
    return out


def _hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", (password or "").encode("utf-8"), salt.encode("ascii"), _PBKDF2_ITERATIONS
    )
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt}${digest.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    if not stored:
        return False
    if stored.startswith("pbkdf2_sha256$"):
        try:
            _, iterations, salt, expected = stored.split("$", 3)
            digest = hashlib.pbkdf2_hmac(
                "sha256",
                (password or "").encode("utf-8"),
                salt.encode("ascii"),
                int(iterations),
            )
            return hmac.compare_digest(digest.hex(), expected)
        except Exception:
            return False
    # Legacy hash from the first local implementation.
    legacy = hashlib.sha256(("salt_" + (password or "")).encode("utf-8")).hexdigest()
    return hmac.compare_digest(legacy, stored)


# ---------------------------------------------------------------------------
# Public user API
# ---------------------------------------------------------------------------

def create_user(name: str, email: str, password: str) -> Optional[str]:
    """Creates a user in Supabase (when available) and the local mirror."""
    email = (email or "").strip().lower()
    if not email:
        return None

    # Guard: check BOTH local SQLite and Supabase so the same email cannot register
    # or claim the 100-credit sign-up grant twice.
    if _sqlite_get(email) or get_user(email):
        return None

    user = {
        "id": str(uuid.uuid4()),
        "name": (name or email.split("@")[0]).strip(),
        "email": email,
        "password_hash": _hash_password(password),
        "approved": True,
        "daily_limit": 100,
        "approval_requested": False,
        "created_at": _utc_now(),
        "updated_at": _utc_now(),
    }

    if _cloud_ok():
        try:
            _cloud_insert_user(user)
        except Exception as exc:
            message = str(exc).lower()
            if "duplicate" in message or "23505" in message or "unique" in message:
                return None
            print(f"[UserStore] Supabase insert failed, keeping local copy: {exc}", flush=True)

    _sqlite_upsert(user)
    return user["id"]


def get_user(email: str) -> Optional[Dict[str, Any]]:
    email = (email or "").strip().lower()
    if not email:
        return None
    if _cloud_ok():
        try:
            cloud_user = _cloud_query_user(email)
            if cloud_user:
                cloud_user["storage"] = "supabase"
                _sqlite_upsert(cloud_user)
                return cloud_user
        except Exception as exc:
            print(f"[UserStore] Supabase read failed: {exc}", flush=True)

    local_user = _sqlite_get(email)
    if local_user:
        local_user["storage"] = "local"
    return local_user


def get_user_by_id(user_id: str) -> Optional[Dict[str, Any]]:
    user_id = str(user_id or "")
    if not user_id:
        return None
    if _cloud_ok():
        try:
            client = _get_cloud_client()
            resp = (
                client.table("app_users")
                .select("*")
                .eq("id", user_id)
                .limit(1)
                .execute()
            )
            if resp.data:
                user = _normalize(resp.data[0])
                user["storage"] = "supabase"
                _sqlite_upsert(user)
                return user
        except Exception as exc:
            print(f"[UserStore] Supabase id read failed: {exc}", flush=True)
    user = _sqlite_get_by_id(user_id)
    if user:
        user["storage"] = "local"
    return user


def verify_user(email: str, password: str) -> Optional[Dict[str, Any]]:
    user = get_user(email)
    if not user:
        return None
    if not _verify_password(password, user.get("password_hash", "")):
        return None

    # Upgrade legacy hashes transparently after a successful login.
    if not str(user.get("password_hash", "")).startswith("pbkdf2_sha256$"):
        new_hash = _hash_password(password)
        update_user(user["email"], password_hash=new_hash)
        user["password_hash"] = new_hash

    update_user(user["email"], last_login_at=_utc_now())
    return user


def update_user(email: str, **fields: Any) -> Optional[Dict[str, Any]]:
    email = (email or "").strip().lower()
    if not email:
        return None
    allowed = {
        "name",
        "password_hash",
        "approved",
        "daily_limit",
        "approval_requested",
        "last_login_at",
    }
    clean = {k: v for k, v in fields.items() if k in allowed}
    if not clean:
        return get_user(email)

    if "approved" in clean:
        clean["approved"] = bool(clean["approved"])
    if "approval_requested" in clean:
        clean["approval_requested"] = bool(clean["approval_requested"])
    if "daily_limit" in clean:
        clean["daily_limit"] = max(1, min(int(clean["daily_limit"]), 1_000_000))

    local = _sqlite_get(email)
    if local:
        merged = {**local, **clean}
        _sqlite_upsert(merged)

    if _cloud_ok():
        try:
            _cloud_update_user(email, clean)
        except Exception as exc:
            print(f"[UserStore] Supabase update failed, local kept: {exc}", flush=True)

    return get_user(email)


def list_users(limit: int = 500) -> List[Dict[str, Any]]:
    local_users = _sqlite_list(limit)
    if not _cloud_ok():
        for user in local_users:
            user["storage"] = "local"
        return local_users

    try:
        cloud_users = _cloud_list_users(limit)
    except Exception as exc:
        print(f"[UserStore] Supabase list failed: {exc}", flush=True)
        for user in local_users:
            user["storage"] = "local"
        return local_users

    merged: Dict[str, Dict[str, Any]] = {}
    for user in local_users:
        user["storage"] = "local"
        merged[user["email"]] = user
    for user in cloud_users:
        user["storage"] = "supabase"
        merged[user["email"]] = user
        _sqlite_upsert(user)

    users = list(merged.values())
    users.sort(key=lambda u: str(u.get("created_at") or ""), reverse=True)
    return users[:limit]


def list_pending_users() -> List[Dict[str, Any]]:
    return [u for u in list_users() if not u.get("approved")]


def approve_user(email: str, daily_limit: Optional[int] = None) -> Optional[Dict[str, Any]]:
    user = get_user(email)
    if not user:
        return None
    fields: Dict[str, Any] = {"approved": True, "approval_requested": False}
    if daily_limit is not None:
        fields["daily_limit"] = daily_limit
    elif int(user.get("daily_limit") or 200) <= 200:
        # Approval removes the 200-lead guest cap unless the admin set a custom limit.
        fields["daily_limit"] = 1_000_000
    return update_user(email, **fields)


def set_limit(email: str, limit: int) -> Optional[Dict[str, Any]]:
    return update_user(email, daily_limit=limit)


def is_approved(email: str) -> bool:
    user = get_user(email)
    return bool(user and user.get("approved"))


def get_limit(email: str) -> int:
    user = get_user(email)
    if not user:
        return 200
    return max(1, int(user.get("daily_limit") or 200))


def request_approval(email: str) -> None:
    user = get_user(email)
    if user and not user.get("approved"):
        update_user(email, approval_requested=True)


def ensure_external_user(email: str, name: str = "", external_id: str = "") -> Optional[Dict[str, Any]]:
    """Mirrors Google/Supabase-auth users into the local approval table."""
    email = (email or "").strip().lower()
    if not email:
        return None
    user = get_user(email)
    if user:
        return user
    user = {
        "id": external_id or str(uuid.uuid4()),
        "name": (name or email.split("@")[0]).strip(),
        "email": email,
        "password_hash": "external_auth$" + secrets.token_hex(16),
        "approved": True,
        "daily_limit": 100,
        "approval_requested": False,
        "created_at": _utc_now(),
        "updated_at": _utc_now(),
    }
    _sqlite_upsert(user)
    if _cloud_ok():
        try:
            _cloud_insert_user(user)
        except Exception:
            pass
    return get_user(email)


# ---------------------------------------------------------------------------
# Sessions (persist across server restarts)
# ---------------------------------------------------------------------------

def _token_hash(token: str) -> str:
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def create_session(subject: str, role: str = "user", days: int = _SESSION_DAYS) -> str:
    init_db()
    prefix = "adm_" if role == "admin" else "loc_"
    token = prefix + secrets.token_urlsafe(32)
    now = _dt.datetime.now(_dt.timezone.utc)
    expires = now + _dt.timedelta(days=days)
    with _db_lock, _conn() as c:
        c.execute(
            "INSERT INTO sessions (token_hash, subject, role, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
            (_token_hash(token), subject, role, now.isoformat(), expires.isoformat()),
        )
        c.commit()
    return token


def get_session_subject(token: str, role: str = "user") -> Optional[str]:
    if not token:
        return None
    init_db()
    now = _dt.datetime.now(_dt.timezone.utc).isoformat()
    with _db_lock, _conn() as c:
        row = c.execute(
            "SELECT subject, expires_at FROM sessions WHERE token_hash = ? AND role = ?",
            (_token_hash(token), role),
        ).fetchone()
        if not row:
            return None
        if str(row["expires_at"] or "") < now:
            c.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))
            c.commit()
            return None
    return str(row["subject"])


def revoke_session(token: str) -> None:
    if not token:
        return
    init_db()
    with _db_lock, _conn() as c:
        c.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))
        c.commit()


def cleanup_sessions() -> None:
    init_db()
    now = _dt.datetime.now(_dt.timezone.utc).isoformat()
    with _db_lock, _conn() as c:
        c.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
        c.commit()


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------

def count_users() -> int:
    init_db()
    with _db_lock, _conn() as c:
        return int(c.execute("SELECT COUNT(*) AS n FROM app_users").fetchone()["n"])


def storage_status(force: bool = False) -> Dict[str, Any]:
    ok = _cloud_ok(force=force)
    return {
        "mode": "supabase" if ok else "local",
        "connected": ok,
        "supabase_url": SUPABASE_URL,
        "error": None if ok else _cloud_state.get("error"),
        "users": count_users(),
    }


def cloud_available(force: bool = False) -> bool:
    return _cloud_ok(force=force)


def cloud_client():
    return _get_cloud_client()


# ---------------------------------------------------------------------------
# App settings / Admin bootstrap password hash
# ---------------------------------------------------------------------------

def hash_password(password: str) -> str:
    """Hashes a password using PBKDF2-HMAC-SHA256 with a random salt."""
    return _hash_password(password)


def verify_password(password: str, stored_hash: str) -> bool:
    """Verifies a password against a stored PBKDF2-HMAC-SHA256 or legacy hash."""
    return _verify_password(password, stored_hash)


def get_admin_password_hash() -> Optional[str]:
    """Returns the bootstrapped admin password hash if set."""
    init_db()
    with _db_lock, _conn() as c:
        row = c.execute(
            "SELECT value FROM app_settings WHERE key = 'admin_password_hash'"
        ).fetchone()
    return str(row["value"]) if row and row["value"] else None


def set_admin_password_hash_once(password_hash: str) -> bool:
    """Persists the admin password hash once; returns False if already configured."""
    if not password_hash:
        return False
    init_db()
    with _db_lock, _conn() as c:
        cursor = c.execute(
            "INSERT OR IGNORE INTO app_settings (key, value, updated_at) VALUES ('admin_password_hash', ?, ?)",
            (password_hash, _utc_now()),
        )
        c.commit()
        return cursor.rowcount > 0


def delete_user(email: str) -> Dict[str, Any]:
    """
    Permanently deletes a user account and revokes all active sessions
    from BOTH Supabase (app_users) and local SQLite (app_users + sessions).
    """
    clean_email = (email or "").strip().lower()
    if not clean_email:
        return {"deleted": False, "sessions_revoked": 0}

    init_db()
    cloud_deleted = False
    if cloud_available():
        try:
            client = _get_cloud_client()
            resp = client.table("app_users").delete().eq("email", clean_email).execute()
            cloud_deleted = bool(resp.data)
        except Exception as exc:
            print(f"[UserStore] Supabase user delete failed for {clean_email}: {exc}", flush=True)

    with _db_lock, _conn() as c:
        cur_u = c.execute("DELETE FROM app_users WHERE email = ?", (clean_email,))
        cur_s = c.execute("DELETE FROM sessions WHERE subject = ?", (clean_email,))
        c.commit()
        local_deleted = cur_u.rowcount > 0
        sessions_revoked = cur_s.rowcount

    return {
        "deleted": bool(cloud_deleted or local_deleted),
        "cloud_deleted": cloud_deleted,
        "local_deleted": local_deleted,
        "sessions_revoked": int(sessions_revoked or 0),
    }


init_db()
