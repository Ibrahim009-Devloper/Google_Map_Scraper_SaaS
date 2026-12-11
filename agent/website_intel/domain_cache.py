"""
30-day SQLite Domain Cache for Website Intelligence.
Caches query-independent Layer-1 extractions (platform, signals, evidence, clean text)
as well as query-specific verdicts keyed by (normalized_domain, query_hash).
"""

import datetime
import hashlib
import json
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from agent.schemas import WebsiteIntelligencePlan
from agent.website_intel.schemas import WebsiteIntelResult
from backend import temp_store


def normalize_cache_domain(url_or_domain: str) -> str:
    """Normalizes a URL or hostname to lowercase root host without www or port."""
    raw = (url_or_domain or "").strip().lower()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "https://" + raw
    try:
        netloc = urlparse(raw).netloc.lower()
        if ":" in netloc:
            netloc = netloc.split(":", 1)[0]
        if netloc.startswith("www."):
            netloc = netloc[4:]
        return netloc.strip(".")
    except Exception:
        return ""


def _is_within_ttl(checked_at_str: Optional[str], ttl_days: int = 30) -> bool:
    if not checked_at_str:
        return False
    try:
        dt = datetime.datetime.fromisoformat(str(checked_at_str).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        age = datetime.datetime.now(datetime.timezone.utc) - dt
        return age <= datetime.timedelta(days=ttl_days)
    except Exception:
        return False


CACHE_SCHEMA_VERSION = 5


def compute_query_hash(intel_plan: WebsiteIntelligencePlan) -> str:
    """Computes a stable SHA-256 hash representing the exact qualification criteria."""
    payload = {
        "schema_version": CACHE_SCHEMA_VERSION,
        "signals_required": dict(sorted((intel_plan.signals_required or {}).items())),
        "niche_labels": sorted(lbl.strip().lower() for lbl in (intel_plan.niche_labels or []) if lbl and lbl.strip()),
        "target_paths": sorted(p.strip().lower() for p in (intel_plan.target_paths or []) if p and p.strip()),
        "proof_criteria": (intel_plan.proof_criteria or "").strip().lower(),
        "reject_if": (intel_plan.reject_if or "").strip().lower(),
        "is_complex_logic": bool(intel_plan.is_complex_logic),
        "raw_condition": (intel_plan.raw_condition or "").strip().lower() if intel_plan.is_complex_logic else "",
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def get_cached_domain_layer1(domain: str, ttl_days: int = 30) -> Optional[Dict[str, Any]]:
    """Returns cached Layer-1 extraction dict if present, current schema version, and younger than ttl_days."""
    norm = normalize_cache_domain(domain)
    if not norm:
        return None
    try:
        with temp_store._sync_db_lock:
            with temp_store.get_sync_connection() as conn:
                row = conn.execute(
                    "SELECT platform, signals_json, evidence_json, clean_text, checked_at "
                    "FROM domain_intel_cache WHERE domain = ?",
                    (norm,),
                ).fetchone()
        if not row or not _is_within_ttl(row["checked_at"], ttl_days=ttl_days):
            return None
        signals = json.loads(row["signals_json"] or "{}")
        if not isinstance(signals, dict) or signals.get("_cache_v") != CACHE_SCHEMA_VERSION:
            return None
        return {
            "domain": norm,
            "platform": row["platform"] or "Custom",
            "signals": {k: v for k, v in signals.items() if k != "_cache_v"},
            "evidence": json.loads(row["evidence_json"] or "[]"),
            "clean_text": row["clean_text"] or "",
            "checked_at": row["checked_at"],
        }
    except Exception:
        return None


def set_cached_domain_layer1(
    domain: str,
    platform: str,
    signals: Dict[str, Any],
    evidence: List[str],
    clean_text: str,
    checked_at: Optional[str] = None,
) -> None:
    """Upserts Layer-1 domain extraction into SQLite cache."""
    norm = normalize_cache_domain(domain)
    if not norm:
        return
    ts = checked_at or datetime.datetime.now(datetime.timezone.utc).isoformat()
    stamped_signals = dict(signals or {})
    stamped_signals["_cache_v"] = CACHE_SCHEMA_VERSION
    try:
        with temp_store._sync_db_lock:
            with temp_store.get_sync_connection() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO domain_intel_cache
                        (domain, platform, signals_json, evidence_json, clean_text, checked_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        norm,
                        platform or "Custom",
                        json.dumps(stamped_signals, ensure_ascii=False),
                        json.dumps(evidence or [], ensure_ascii=False),
                        clean_text or "",
                        ts,
                    ),
                )
                conn.commit()
    except Exception:
        pass


def get_cached_verdict(domain: str, query_hash: str, ttl_days: int = 30) -> Optional[WebsiteIntelResult]:
    """Returns cached WebsiteIntelResult for (domain, query_hash) if within TTL."""
    norm = normalize_cache_domain(domain)
    if not norm or not query_hash:
        return None
    try:
        with temp_store._sync_db_lock:
            with temp_store.get_sync_connection() as conn:
                row = conn.execute(
                    "SELECT result_json, checked_at FROM domain_verdict_cache "
                    "WHERE domain = ? AND query_hash = ?",
                    (norm, query_hash),
                ).fetchone()
        if not row or not _is_within_ttl(row["checked_at"], ttl_days=ttl_days):
            return None
        data = json.loads(row["result_json"])
        return WebsiteIntelResult.model_validate(data)
    except Exception:
        return None


def set_cached_verdict(domain: str, query_hash: str, result: WebsiteIntelResult) -> None:
    """Persists a finalized WebsiteIntelResult for (domain, query_hash)."""
    norm = normalize_cache_domain(domain)
    if not norm or not query_hash:
        return
    ts = result.website_intel_checked_at or datetime.datetime.now(datetime.timezone.utc).isoformat()
    try:
        with temp_store._sync_db_lock:
            with temp_store.get_sync_connection() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO domain_verdict_cache
                        (domain, query_hash, result_json, checked_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        norm,
                        query_hash,
                        json.dumps(result.to_lead_dict(), ensure_ascii=False),
                        ts,
                    ),
                )
                conn.commit()
    except Exception:
        pass
