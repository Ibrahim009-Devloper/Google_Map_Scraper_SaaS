"""
Optional Neon / PostgreSQL health and schema helper.
Uses psycopg2 or psycopg if installed; never crashes if the driver or DATABASE_URL is missing.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, Optional

try:
    import psycopg2  # type: ignore
except ImportError:
    psycopg2 = None  # type: ignore

try:
    import psycopg  # type: ignore
except ImportError:
    psycopg = None  # type: ignore


_schema_initialized = False


def _clean_env(val: Optional[str]) -> str:
    if not val:
        return ""
    return val.strip().strip('"').strip("'").strip()


def _redact_url(url: str) -> str:
    return re.sub(r":([^:@/]+)@", ":****@", url)


def _connect(conn_url: str):
    if psycopg2 is not None:
        return psycopg2.connect(conn_url, connect_timeout=5)
    if psycopg is not None:
        return psycopg.connect(conn_url, connect_timeout=5)
    return None


def init_neon_schema() -> bool:
    """Initializes core Neon Postgres tables if DATABASE_URL and a Postgres driver are available."""
    global _schema_initialized
    if _schema_initialized:
        return True

    conn_url = _clean_env(os.getenv("DATABASE_URL"))
    if not conn_url or not conn_url.startswith("postgres"):
        return False
    if psycopg2 is None and psycopg is None:
        return False

    conn = None
    try:
        conn = _connect(conn_url)
        if conn is None:
            return False
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS app_users (
                    id VARCHAR(64) PRIMARY KEY,
                    name VARCHAR(255),
                    email VARCHAR(255) UNIQUE NOT NULL,
                    password_hash VARCHAR(255),
                    approved BOOLEAN DEFAULT FALSE,
                    daily_limit INTEGER DEFAULT 200,
                    approval_requested BOOLEAN DEFAULT TRUE,
                    created_at TIMESTAMPTZ,
                    updated_at TIMESTAMPTZ
                );

                CREATE TABLE IF NOT EXISTS app_jobs (
                    id VARCHAR(64) PRIMARY KEY,
                    user_id VARCHAR(64),
                    prompt TEXT,
                    status VARCHAR(32),
                    target INTEGER,
                    leads_count INTEGER,
                    created_at TIMESTAMPTZ,
                    completed_at TIMESTAMPTZ,
                    error TEXT
                );

                CREATE TABLE IF NOT EXISTS app_leads (
                    id SERIAL PRIMARY KEY,
                    job_id VARCHAR(64),
                    name VARCHAR(255),
                    category VARCHAR(255),
                    phone VARCHAR(64),
                    address TEXT,
                    website VARCHAR(512),
                    email VARCHAR(255),
                    rating NUMERIC(3,2),
                    reviews_count INTEGER,
                    socials JSONB,
                    created_at TIMESTAMPTZ
                );

                CREATE TABLE IF NOT EXISTS app_store_state (
                    key VARCHAR(128) PRIMARY KEY,
                    data JSONB,
                    updated_at TIMESTAMPTZ
                );
                """
            )
        conn.commit()
        _schema_initialized = True
        return True
    except Exception:
        return False
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def check_neon_health() -> Dict[str, Any]:
    """Checks Neon / Postgres connectivity without raising if unconfigured or driver is missing."""
    conn_url = _clean_env(os.getenv("DATABASE_URL"))
    if not conn_url:
        return {
            "connected": False,
            "error": "DATABASE_URL is not set for Neon / Postgres.",
            "url": "",
        }
    if not conn_url.startswith("postgres"):
        return {
            "connected": False,
            "error": "Invalid DATABASE_URL format.",
            "url": _redact_url(conn_url),
        }
    if psycopg2 is None and psycopg is None:
        return {
            "connected": False,
            "error": "Postgres driver (psycopg2/psycopg) is not installed.",
            "url": _redact_url(conn_url),
        }

    conn = None
    try:
        init_neon_schema()
        conn = _connect(conn_url)
        if conn is None:
            return {
                "connected": False,
                "error": "Postgres driver unavailable.",
                "url": _redact_url(conn_url),
            }
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        return {
            "connected": True,
            "error": None,
            "url": _redact_url(conn_url),
        }
    except Exception as exc:
        return {
            "connected": False,
            "error": str(exc),
            "url": _redact_url(conn_url),
        }
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
