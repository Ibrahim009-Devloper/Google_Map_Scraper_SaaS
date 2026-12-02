"""
Central smart proxy pool for LeadPulse scraping.

Merges Webshare proxies from ``WEBSHARE_PROXIES`` (or local ``proxies.txt``)
with admin-managed custom proxies persisted in SQLite (up to 2,500 total).
Supports ``ip:port:username:password``, ``username:password@ip:port``,
``ip:port``, and ``http(s)/socks5://...`` formats.

Secrets are never logged: only ``host:port`` labels are exposed, and exception
text is redacted before it reaches logs or responses.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union
from urllib.parse import quote, urlsplit, urlunsplit

logger = logging.getLogger("proxy_manager")

_ALLOWED_SCHEMES = {"http", "https", "socks4", "socks5", "socks5h"}
_USERINFO_RE = re.compile(
    r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]*://)[^/@\s]+@"
)
_BARE_USERINFO_RE = re.compile(
    r"(?P<creds>[^/@\s:]+:[^/@\s]+)@(?P<host>[A-Za-z0-9.-]+:\d+)"
)
_COLON_CREDS_RE = re.compile(
    r"\b(\d{1,3}(?:\.\d{1,3}){3}:\d{2,5}):[^:\s,;]+:[^\s,;]+"
)

COOLDOWN_SECONDS_BASE = 60.0
DOWN_COOLDOWN_SECONDS = 5 * 60.0
MAX_CONSECUTIVE_FAILURES = 3
MAX_PROXIES_ALLOWED = 2500


def _iso_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat()


def make_proxy_id(url: str) -> str:
    return "px_" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]


@dataclass
class ProxyEndpoint:
    """A single proxy endpoint with runtime health & latency state."""

    url: str
    host: str
    port: int
    id: str = ""
    source: str = "env"  # 'env' | 'admin'
    has_auth: bool = False
    status: str = "untested"  # 'healthy' | 'cooldown' | 'down' | 'untested'
    success_count: int = 0
    fail_count: int = 0
    consecutive_failures: int = 0
    latency_ms: Optional[int] = None
    last_checked_at: Optional[str] = None
    last_error: Optional[str] = None
    cooldown_until: float = 0.0
    in_use_count: int = 0

    def __post_init__(self) -> None:
        if not self.id:
            self.id = make_proxy_id(self.url)

    @property
    def label(self) -> str:
        return f"{self.host}:{self.port}"

    def curl_kwargs(self) -> Dict[str, Any]:
        """kwargs accepted by ``curl_cffi.requests.get``."""
        return {"proxy": self.url}

    def to_public_dict(self, now_mono: Optional[float] = None) -> Dict[str, Any]:
        now = time.monotonic() if now_mono is None else now_mono
        cooldown_rem = (
            max(0, int((self.cooldown_until - now) + 0.999))
            if self.cooldown_until > now
            else 0
        )
        return {
            "id": self.id,
            "label": self.label,
            "source": self.source,
            "has_auth": self.has_auth,
            "status": self.status,
            "success_count": self.success_count,
            "fail_count": self.fail_count,
            "consecutive_failures": self.consecutive_failures,
            "latency_ms": self.latency_ms,
            "last_checked_at": self.last_checked_at,
            "last_error": self.last_error,
            "cooldown_remaining_sec": cooldown_rem,
            "in_use": self.in_use_count,
        }


def redact_proxy_text(value: Any) -> str:
    """Removes credentials from any text before it is logged or stored."""
    text = str(value or "")
    text = _USERINFO_RE.sub(lambda match: f"{match.group('scheme')}***@", text)
    text = _BARE_USERINFO_RE.sub(lambda match: f"***@{match.group('host')}", text)
    text = _COLON_CREDS_RE.sub(r"\1:***:***", text)
    return text


def parse_proxy(raw: str) -> Optional[ProxyEndpoint]:
    """Parses one proxy entry into a usable ProxyEndpoint."""
    text = str(raw or "").strip().strip("\"'").strip()
    if not text or text.startswith("#"):
        return None

    if "://" in text:
        parts = urlsplit(text)
        scheme = (parts.scheme or "http").lower()
        if scheme not in _ALLOWED_SCHEMES:
            return None
        host = parts.hostname
        if not host:
            return None
        try:
            port = int(parts.port or (443 if scheme == "https" else 80))
        except ValueError:
            return None
        if not 1 <= port <= 65535:
            return None

        user = parts.username or ""
        password = parts.password or ""
        has_auth = bool(user or password)
        if user:
            auth = quote(user, safe="")
            if password:
                auth += ":" + quote(password, safe="")
            netloc = f"{auth}@{host}:{port}"
        else:
            netloc = f"{host}:{port}"
        url = urlunsplit((scheme, netloc, "", "", ""))
        return ProxyEndpoint(url=url, host=host, port=port, has_auth=has_auth)

    if "@" in text:
        return parse_proxy(f"http://{text}")

    # Webshare's plain-text export: ip:port:username:password (password may contain ':')
    pieces = text.split(":")
    if len(pieces) < 2:
        return None
    host, port_text = pieces[0].strip(), pieces[1].strip()
    if not host or not port_text.isdigit():
        return None
    port = int(port_text)
    if not 1 <= port <= 65535:
        return None

    user = pieces[2].strip() if len(pieces) >= 3 else ""
    password = ":".join(pieces[3:]).strip() if len(pieces) >= 4 else ""
    has_auth = bool(user or password)
    if len(pieces) >= 4 and (not user or not password):
        return None
    if user:
        auth = quote(user, safe="")
        if password:
            auth += ":" + quote(password, safe="")
        netloc = f"{auth}@{host}:{port}"
    else:
        netloc = f"{host}:{port}"
    return ProxyEndpoint(url=f"http://{netloc}", host=host, port=port, has_auth=has_auth)


def parse_proxy_input(raw_source: str) -> Tuple[List[ProxyEndpoint], int]:
    """Parses comma-, semicolon-, newline-, or space-separated proxies; returns (entries, invalid_count)."""
    if not raw_source or not str(raw_source).strip():
        return [], 0

    tokens: List[str] = []
    for line in re.split(r"[\r\n,;]+", str(raw_source)):
        trimmed = line.strip()
        if not trimmed or trimmed.startswith("#"):
            continue
        tokens.extend(t for t in trimmed.split() if t)

    entries: List[ProxyEndpoint] = []
    seen: Set[str] = set()
    invalid_count = 0

    for token in tokens:
        clean = token.strip().strip("\"'").strip()
        if not clean or clean.startswith("#"):
            continue
        ep = parse_proxy(clean)
        if ep is None:
            invalid_count += 1
            continue
        if ep.url not in seen:
            seen.add(ep.url)
            entries.append(ep)

    return entries, invalid_count


def parse_proxy_list(value: str) -> List[ProxyEndpoint]:
    """Parses comma-, newline- or space-separated proxy entries."""
    entries, _ = parse_proxy_input(value)
    return entries


def _log_proxy_event(level: str, message: str) -> None:
    try:
        from backend import temp_store

        temp_store.log_event_sync(level, "proxy", message)
    except Exception:
        pass


def _load_custom_proxies() -> List[str]:
    local_proxies: List[str] = []
    try:
        from backend import temp_store

        local_proxies = temp_store.get_custom_proxies_sync()
    except Exception:
        local_proxies = []

    try:
        from backend import cloud_store

        cloud_proxies = cloud_store.load_custom_proxies()
        if cloud_proxies is not None:
            if cloud_proxies:
                try:
                    from backend import temp_store

                    temp_store.set_custom_proxies_sync(cloud_proxies)
                except Exception:
                    pass
                return cloud_proxies
            if local_proxies:
                # First-time migration: push existing local proxies into Supabase.
                cloud_store.save_custom_proxies(local_proxies)
                return local_proxies
            return []
    except Exception:
        pass
    return local_proxies


def _save_custom_proxies(proxies: List[str]) -> None:
    try:
        from backend import temp_store

        temp_store.set_custom_proxies_sync(proxies)
    except Exception as exc:
        logger.warning("Failed to persist custom proxies locally: %s", redact_proxy_text(exc))
    try:
        from backend import cloud_store

        cloud_store.save_custom_proxies(proxies)
    except Exception as exc:
        logger.warning("Failed to persist custom proxies to Supabase: %s", redact_proxy_text(exc))


class ProxyManager:
    """Smart proxy pool with health lifecycle, latency/load-aware acquisition, and SQLite persistence."""

    def __init__(
        self,
        source: Optional[str] = None,
        proxy_file: Optional[Path] = None,
        cooldown_seconds: float = COOLDOWN_SECONDS_BASE,
        use_persisted_custom: Optional[bool] = None,
    ) -> None:
        # ``None`` means "read the environment"; an empty string explicitly
        # disables env proxies, which is useful in tests.
        self._source_env = os.getenv("WEBSHARE_PROXIES", "") if source is None else source
        self._warn_when_empty = source is None
        self._use_persisted_custom = (source is None) if use_persisted_custom is None else use_persisted_custom
        self._proxy_file = Path(proxy_file) if proxy_file is not None else Path(__file__).resolve().parent / "proxies.txt"
        self._cooldown_seconds = float(cooldown_seconds)
        self._lock = threading.RLock()
        self._endpoints: List[ProxyEndpoint] = []
        self._round_robin_index = 0
        self._is_health_checking = False
        self._fallback_notice_logged = False
        self._no_proxy_warning_emitted = False
        self.reload()

    @property
    def count(self) -> int:
        with self._lock:
            return len(self._endpoints)

    @property
    def labels(self) -> List[str]:
        with self._lock:
            return [endpoint.label for endpoint in self._endpoints]

    def _read_env_or_file_source(self) -> str:
        value = str(self._source_env or "").strip()
        if value:
            return value
        if self._source_env == "" and not self._warn_when_empty:
            return ""
        try:
            if self._proxy_file.exists():
                return self._proxy_file.read_text(encoding="utf-8-sig")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not read proxy file %s: %s", self._proxy_file.name, redact_proxy_text(exc))
        return ""

    def _copy_state(self, target: ProxyEndpoint, prev: Optional[ProxyEndpoint], source: str) -> ProxyEndpoint:
        target.source = source
        if prev is not None:
            target.status = prev.status
            target.success_count = prev.success_count
            target.fail_count = prev.fail_count
            target.consecutive_failures = prev.consecutive_failures
            target.latency_ms = prev.latency_ms
            target.last_checked_at = prev.last_checked_at
            target.last_error = prev.last_error
            target.cooldown_until = prev.cooldown_until
            target.in_use_count = 0
        return target

    def reload(self) -> List[ProxyEndpoint]:
        """Reloads the pool from env/file + SQLite custom proxies, preserving runtime stats."""
        with self._lock:
            prev_by_url = {e.url: e for e in self._endpoints}
            next_list: List[ProxyEndpoint] = []
            seen_urls: Set[str] = set()

            env_entries, _ = parse_proxy_input(self._read_env_or_file_source())
            for entry in env_entries:
                if entry.url in seen_urls or len(next_list) >= MAX_PROXIES_ALLOWED:
                    continue
                seen_urls.add(entry.url)
                next_list.append(self._copy_state(entry, prev_by_url.get(entry.url), "env"))

            if self._use_persisted_custom:
                custom_raw = _load_custom_proxies()
                admin_entries, _ = parse_proxy_input("\n".join(custom_raw))
                for entry in admin_entries:
                    if entry.url in seen_urls or len(next_list) >= MAX_PROXIES_ALLOWED:
                        continue
                    seen_urls.add(entry.url)
                    next_list.append(self._copy_state(entry, prev_by_url.get(entry.url), "admin"))

            self._endpoints = next_list
            self._round_robin_index = 0

        if next_list:
            logger.info(
                "Proxy pool ready: %d endpoints (%s).",
                len(next_list),
                ", ".join(ep.label for ep in next_list[:10]) + ("..." if len(next_list) > 10 else ""),
            )
        elif self._warn_when_empty and not self._no_proxy_warning_emitted:
            self._no_proxy_warning_emitted = True
            message = (
                "WEBSHARE_PROXIES is empty and no custom proxies are configured. "
                "Scraping will use the direct connection; on Render this can trigger HTTP 429."
            )
            logger.warning(message)
            print(f"[Proxy] WARNING: {message}", flush=True)
        return list(next_list)

    def _refresh_expired_cooldowns_locked(self) -> None:
        now = time.monotonic()
        for ep in self._endpoints:
            if ep.status in ("cooldown", "down") and ep.cooldown_until > 0 and now >= ep.cooldown_until:
                ep.status = "untested"
                ep.consecutive_failures = 0
                ep.cooldown_until = 0.0

    def get_usable_endpoints(self) -> List[ProxyEndpoint]:
        with self._lock:
            self._refresh_expired_cooldowns_locked()
            return [ep for ep in self._endpoints if ep.status in ("healthy", "untested")]

    def get_execution_plan(self, desired_workers: int = 10) -> Dict[str, Any]:
        """
        Decides worker scaling and execution mode:
        - Up to desired_workers when >= desired_workers usable proxies exist.
        - Scales down to usable count when fewer proxies are available.
        - Falls back to direct IP (max 3 workers) when 0 proxies are usable.
        """
        with self._lock:
            self._refresh_expired_cooldowns_locked()
            usable = [ep for ep in self._endpoints if ep.status in ("healthy", "untested")]
            total = len(self._endpoints)
            if usable:
                self._fallback_notice_logged = False
                return {
                    "mode": "proxy",
                    "active_workers": min(max(1, desired_workers), len(usable)),
                    "healthy_proxies": len(usable),
                    "total_proxies": total,
                }
            if total > 0 and not self._fallback_notice_logged:
                self._fallback_notice_logged = True
                _log_proxy_event(
                    "WARN",
                    f"All {total} proxies are currently down or in cooldown. Switching to Server Direct IP fallback.",
                )
            return {
                "mode": "direct",
                "active_workers": min(3, max(1, desired_workers)),
                "healthy_proxies": 0,
                "total_proxies": total,
            }

    def acquire(self, excluded_ids: Optional[Set[str]] = None) -> Optional[ProxyEndpoint]:
        """Acquires a proxy preferring lowest active load, verified healthy status, and lowest latency."""
        with self._lock:
            self._refresh_expired_cooldowns_locked()
            usable = [
                ep
                for ep in self._endpoints
                if ep.status in ("healthy", "untested") and (not excluded_ids or ep.id not in excluded_ids)
            ]
            if not usable:
                return None

            sorted_eps = sorted(
                usable,
                key=lambda ep: (
                    ep.in_use_count,
                    0 if ep.status == "healthy" else 1,
                    ep.latency_ms if ep.latency_ms is not None else 9999,
                ),
            )
            min_load = sorted_eps[0].in_use_count
            tier = [ep for ep in sorted_eps if ep.in_use_count == min_load]
            chosen = tier[self._round_robin_index % len(tier)]
            self._round_robin_index = (self._round_robin_index + 1) % max(1, len(tier))
            chosen.in_use_count += 1
            return chosen

    def release(self, endpoint: Optional[ProxyEndpoint]) -> None:
        if endpoint is None:
            return
        with self._lock:
            endpoint.in_use_count = max(0, endpoint.in_use_count - 1)

    def next(self) -> Optional[ProxyEndpoint]:
        """Returns the next usable proxy, or None if all are unavailable."""
        return self.acquire()

    def request_kwargs(self, endpoint: Optional[ProxyEndpoint] = None) -> Tuple[Optional[ProxyEndpoint], Dict[str, Any]]:
        """Returns an endpoint plus kwargs for ``curl_cffi.requests.get``."""
        ep = endpoint if endpoint is not None else self.next()
        if ep is None:
            return None, {}
        return ep, ep.curl_kwargs()

    def mark_success(self, endpoint: Optional[ProxyEndpoint], latency_ms: Optional[float] = None) -> None:
        """Marks a proxy healthy and clears cooldown/failure counters."""
        if endpoint is None:
            return
        with self._lock:
            endpoint.status = "healthy"
            endpoint.success_count += 1
            endpoint.consecutive_failures = 0
            endpoint.cooldown_until = 0.0
            endpoint.last_error = None
            endpoint.last_checked_at = _iso_now()
            if latency_ms is not None:
                try:
                    endpoint.latency_ms = max(0, int(round(float(latency_ms))))
                except (TypeError, ValueError):
                    pass

    def _prune_broken_proxy_locked(self, endpoint: ProxyEndpoint, reason: str) -> None:
        """Removes a permanently broken/repeatedly-failing proxy from memory and SQLite custom storage."""
        self._endpoints = [ep for ep in self._endpoints if ep.id != endpoint.id]
        if endpoint.source == "admin":
            try:
                current = _load_custom_proxies()
                entries, _ = parse_proxy_input("\n".join(current))
                remaining = [e.url for e in entries if e.id != endpoint.id]
                if len(remaining) != len(current):
                    _save_custom_proxies(remaining)
            except Exception as exc:
                logger.warning("Failed to prune broken proxy %s from SQLite: %s", endpoint.label, redact_proxy_text(exc))
        msg = f"Auto-removed broken proxy {endpoint.label} ({reason})."
        logger.warning(msg)
        _log_proxy_event("WARN", msg)

    def mark_failed(
        self,
        endpoint: Optional[ProxyEndpoint],
        reason: str = "request failed",
        http_status: Optional[int] = None,
    ) -> None:
        """Places a proxy into cooldown, or auto-removes it if dead/407 or failing repeatedly."""
        if endpoint is None:
            return
        clean_reason = redact_proxy_text(reason)[:140]
        is_auth_or_dead = http_status == 407 or bool(
            re.search(
                r"407|proxy authentication|Proxy Tunnel rejected|ECONNREFUSED|ENOTFOUND|ERR_PROXY",
                clean_reason,
                re.IGNORECASE,
            )
        )
        with self._lock:
            endpoint.fail_count += 1
            endpoint.consecutive_failures += 1
            endpoint.last_error = clean_reason
            endpoint.last_checked_at = _iso_now()
            now = time.monotonic()
            if is_auth_or_dead or endpoint.consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                endpoint.status = "down"
                self._prune_broken_proxy_locked(endpoint, clean_reason)
            else:
                endpoint.status = "cooldown"
                backoff = self._cooldown_seconds * min(3, endpoint.consecutive_failures)
                endpoint.cooldown_until = now + backoff
                msg = f"Proxy {endpoint.label} in cooldown ({clean_reason})."
                logger.warning(msg)

    def check_single_proxy(
        self,
        target: Union[str, ProxyEndpoint],
        timeout_seconds: float = 6.5,
    ) -> bool:
        """Tests a single proxy against Google's 204 endpoint and updates its health status."""
        if isinstance(target, str):
            with self._lock:
                ep = next((e for e in self._endpoints if e.id == target), None)
        else:
            ep = target

        if ep is None:
            return False

        started = time.monotonic()
        try:
            from curl_cffi import requests as curl_requests

            resp = curl_requests.get(
                "https://www.google.com/generate_204",
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
                    )
                },
                timeout=timeout_seconds,
                **ep.curl_kwargs(),
            )
            latency_ms = (time.monotonic() - started) * 1000.0
            status_code = int(getattr(resp, "status_code", 0) or 0)
            if status_code in (200, 204):
                self.mark_success(ep, latency_ms=latency_ms)
                return True
            self.mark_failed(ep, f"Health check HTTP {status_code}", http_status=status_code)
            return False
        except Exception as exc:
            err_msg = redact_proxy_text(exc)
            is_auth = bool(re.search(r"407|proxy authentication", err_msg, re.IGNORECASE))
            self.mark_failed(
                ep,
                f"Health check failed: {err_msg}",
                http_status=407 if is_auth else None,
            )
            return False

    def check_proxies(
        self,
        proxy_id: Optional[str] = None,
        max_batch: Optional[int] = None,
        concurrency: int = 20,
    ) -> Dict[str, int]:
        """Checks one proxy (by proxy_id) or all/batch proxies concurrently."""
        if proxy_id:
            with self._lock:
                target = next((e for e in self._endpoints if e.id == proxy_id), None)
            if target is None:
                return {"checked": 0, "healthy": 0, "failed": 0}
            ok = self.check_single_proxy(target)
            return {"checked": 1, "healthy": 1 if ok else 0, "failed": 0 if ok else 1}

        with self._lock:
            if self._is_health_checking:
                return {"checked": 0, "healthy": 0, "failed": 0}
            self._is_health_checking = True
            targets = list(self._endpoints[:max_batch] if max_batch else self._endpoints)

        if not targets:
            with self._lock:
                self._is_health_checking = False
            return {"checked": 0, "healthy": 0, "failed": 0}

        healthy = 0
        failed = 0
        workers = max(1, min(concurrency, 30, len(targets)))
        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(self.check_single_proxy, ep) for ep in targets]
                for fut in as_completed(futures):
                    try:
                        if fut.result():
                            healthy += 1
                        else:
                            failed += 1
                    except Exception:
                        failed += 1
            _log_proxy_event(
                "SUCCESS" if healthy > 0 else "WARN",
                f"Proxy health check finished: {healthy}/{len(targets)} healthy, {failed} down/cooldown.",
            )
            return {"checked": len(targets), "healthy": healthy, "failed": failed}
        finally:
            with self._lock:
                self._is_health_checking = False

    def add_proxies(
        self,
        raw_text: str,
        mode: str = "append",
        auto_check: bool = True,
    ) -> Dict[str, Any]:
        """Adds or replaces custom proxies in SQLite, reloads the pool, and optionally health-checks."""
        clean_mode = "replace" if str(mode).lower() == "replace" else "append"
        entries, invalid_count = parse_proxy_input(raw_text)
        existing_custom = [] if clean_mode == "replace" else _load_custom_proxies()
        merged: List[str] = list(existing_custom)
        seen = set(merged)

        added = 0
        for entry in entries:
            if len(merged) >= MAX_PROXIES_ALLOWED:
                break
            if entry.url not in seen:
                seen.add(entry.url)
                merged.append(entry.url)
                added += 1

        _save_custom_proxies(merged)
        self._use_persisted_custom = True
        self.reload()

        if auto_check and added > 0:
            threading.Thread(target=self.check_proxies, daemon=True).start()

        _log_proxy_event(
            "INFO",
            f"Admin updated proxy pool ({clean_mode}): +{added} added, {invalid_count} invalid skipped, total active={self.count}.",
        )
        return {
            "added": added,
            "invalid": invalid_count,
            "total": self.count,
        }

    def remove_proxy(self, proxy_id: str) -> bool:
        """Removes an admin-managed custom proxy by ID and reloads."""
        with self._lock:
            target = next((e for e in self._endpoints if e.id == proxy_id and e.source == "admin"), None)
        if target is None:
            return False
        current = _load_custom_proxies()
        entries, _ = parse_proxy_input("\n".join(current))
        remaining = [e.url for e in entries if e.id != proxy_id]
        _save_custom_proxies(remaining)
        self.reload()
        _log_proxy_event("INFO", f"Admin removed proxy {target.label}.")
        return True

    def clear_custom_proxies(self) -> int:
        """Clears all admin-managed custom proxies from SQLite and reloads."""
        prev_count = len(_load_custom_proxies())
        _save_custom_proxies([])
        self.reload()
        _log_proxy_event("WARN", f"Admin cleared {prev_count} custom proxies.")
        return prev_count

    def revive_proxies(self) -> int:
        """Resets all proxies to 'untested' and clears cooldown/error state."""
        with self._lock:
            for ep in self._endpoints:
                ep.status = "untested"
                ep.consecutive_failures = 0
                ep.cooldown_until = 0.0
                ep.last_error = None
            self._fallback_notice_logged = False
            revived = len(self._endpoints)
        _log_proxy_event("INFO", f"Admin revived all {revived} proxies.")
        return revived

    def get_snapshot(
        self,
        limit: int = 250,
        status: str = "",
        search: str = "",
    ) -> Dict[str, Any]:
        """Returns pool health summary and filtered list of proxy public metadata."""
        with self._lock:
            self._refresh_expired_cooldowns_locked()
            plan = self.get_execution_plan(10)
            now = time.monotonic()

            healthy = sum(1 for ep in self._endpoints if ep.status == "healthy")
            untested = sum(1 for ep in self._endpoints if ep.status == "untested")
            cooldown = sum(1 for ep in self._endpoints if ep.status == "cooldown")
            down = sum(1 for ep in self._endpoints if ep.status == "down")

            filtered = list(self._endpoints)
            clean_status = (status or "").strip().lower()
            if clean_status and clean_status != "all":
                filtered = [ep for ep in filtered if ep.status == clean_status]

            clean_search = (search or "").strip().lower()
            if clean_search:
                filtered = [
                    ep
                    for ep in filtered
                    if clean_search in ep.label.lower()
                    or clean_search in (ep.last_error or "").lower()
                ]

            bounded_limit = min(1000, max(1, int(limit or 250)))
            proxies = [ep.to_public_dict(now_mono=now) for ep in filtered[:bounded_limit]]

            return {
                "total": len(self._endpoints),
                "healthy": healthy,
                "untested": untested,
                "cooldown": cooldown,
                "down": down,
                "checking": self._is_health_checking,
                "execution_mode": plan["mode"],
                "active_workers": plan["active_workers"],
                "proxies": proxies,
            }


# ---------------------------------------------------------------------------
# Per-job proxy audit tracking helpers (delegating to temp_store)
# ---------------------------------------------------------------------------

def record_job_proxy_event(
    job_id: Optional[str],
    proxy_id: str,
    label: str,
    mode: str = "proxy",
    ok: bool = True,
    blocked: bool = False,
    reason: Optional[str] = None,
) -> None:
    from backend import temp_store

    temp_store.record_job_proxy_event_sync(
        job_id=job_id,
        proxy_id=proxy_id,
        label=label,
        mode=mode,
        ok=ok,
        blocked=blocked,
        reason=reason,
    )


def get_job_proxy_stats(job_id: str) -> Dict[str, Any]:
    from backend import temp_store

    return temp_store.get_job_proxy_stats_sync(job_id)


def get_job_proxy_summary(job_id: str) -> Dict[str, Any]:
    from backend import temp_store

    return temp_store.get_job_proxy_summary_sync(job_id)


_manager: Optional[ProxyManager] = None
_manager_lock = threading.Lock()


def get_proxy_manager() -> ProxyManager:
    """Returns the process-wide proxy manager, creating it on first use."""
    global _manager
    if _manager is None:
        with _manager_lock:
            if _manager is None:
                from config import PROXY_FILE_PATH, WEBSHARE_PROXIES

                _manager = ProxyManager(
                    source=WEBSHARE_PROXIES,
                    proxy_file=PROXY_FILE_PATH,
                    use_persisted_custom=True,
                )
    return _manager


def reset_proxy_manager() -> None:
    """Forces a reload from the environment and SQLite (used by tests and admin refresh)."""
    global _manager
    with _manager_lock:
        _manager = None
