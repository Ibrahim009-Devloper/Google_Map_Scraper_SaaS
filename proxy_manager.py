"""
Central proxy pool for LeadPulse scraping.

Reads Webshare proxies from the ``WEBSHARE_PROXIES`` environment variable or a
local ``proxies.txt`` file. Both ``ip:port:username:password`` and fully formed
``http://username:password@ip:port`` entries are accepted.

Secrets are never logged: only ``host:port`` labels are exposed, and exception
text is redacted before it reaches the console.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import quote, urlsplit, urlunsplit

logger = logging.getLogger("proxy_manager")

_ALLOWED_SCHEMES = {"http", "https", "socks4", "socks5", "socks5h"}
_USERINFO_RE = re.compile(
    r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]*://)[^/@\s]+@"
)
_BARE_USERINFO_RE = re.compile(
    r"(?P<creds>[^/@\s:]+:[^/@\s]+)@(?P<host>[A-Za-z0-9.-]+:\d+)"
)
_DEFAULT_COOLDOWN_SECONDS = 45.0


@dataclass(frozen=True)
class ProxyEndpoint:
    """A single proxy with a secret-safe display label."""

    url: str
    host: str
    port: int

    @property
    def label(self) -> str:
        return f"{self.host}:{self.port}"

    def curl_kwargs(self) -> Dict[str, Any]:
        """kwargs accepted by ``curl_cffi.requests.get``."""
        return {"proxy": self.url}


def redact_proxy_text(value: Any) -> str:
    """Removes ``user:pass@`` from any text before it is logged."""
    text = str(value or "")
    text = _USERINFO_RE.sub(lambda match: f"{match.group('scheme')}***@", text)
    return _BARE_USERINFO_RE.sub(lambda match: f"***@{match.group('host')}", text)


def parse_proxy(raw: str) -> Optional[ProxyEndpoint]:
    """Parses one Webshare proxy entry into a usable proxy URL."""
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
        if user:
            auth = quote(user, safe="")
            if password:
                auth += ":" + quote(password, safe="")
            netloc = f"{auth}@{host}:{port}"
        else:
            netloc = f"{host}:{port}"
        return ProxyEndpoint(urlunsplit((scheme, netloc, "", "", "")), host, port)

    # Webshare's plain-text export: ip:port:username:password
    pieces = text.split(":")
    if len(pieces) < 2 or len(pieces) > 4:
        return None
    host, port_text = pieces[0].strip(), pieces[1].strip()
    if not host or not port_text.isdigit():
        return None
    port = int(port_text)
    if not 1 <= port <= 65535:
        return None

    user = pieces[2].strip() if len(pieces) >= 3 else ""
    password = ":".join(pieces[3:]).strip() if len(pieces) >= 4 else ""
    if user:
        auth = quote(user, safe="")
        if password:
            auth += ":" + quote(password, safe="")
        netloc = f"{auth}@{host}:{port}"
    else:
        netloc = f"{host}:{port}"
    return ProxyEndpoint(f"http://{netloc}", host, port)


def parse_proxy_list(value: str) -> List[ProxyEndpoint]:
    """Parses comma-, newline- or space-separated proxy entries."""
    if not value:
        return []
    endpoints: List[ProxyEndpoint] = []
    seen = set()
    for piece in re.split(r"[\s,]+", str(value)):
        endpoint = parse_proxy(piece)
        if endpoint and endpoint.url not in seen:
            seen.add(endpoint.url)
            endpoints.append(endpoint)
    return endpoints


class ProxyManager:
    """Round-robin proxy pool that quarantines failed endpoints temporarily."""

    def __init__(
        self,
        source: Optional[str] = None,
        proxy_file: Optional[Path] = None,
        cooldown_seconds: float = _DEFAULT_COOLDOWN_SECONDS,
    ) -> None:
        # ``None`` means "read the environment"; an empty string explicitly
        # disables proxies, which is useful in tests.
        self._source_env = os.getenv("WEBSHARE_PROXIES", "") if source is None else source
        self._warn_when_empty = source is None
        self._proxy_file = Path(proxy_file) if proxy_file is not None else Path(__file__).resolve().parent / "proxies.txt"
        self._cooldown_seconds = float(cooldown_seconds)
        self._lock = threading.RLock()
        self._endpoints: List[ProxyEndpoint] = []
        self._cooldown_until: Dict[str, float] = {}
        self._index = 0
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

    def _read_source(self) -> str:
        value = str(self._source_env or "").strip()
        if value:
            return value
        try:
            if self._proxy_file.exists():
                return self._proxy_file.read_text(encoding="utf-8-sig")
        except Exception as exc:  # noqa: BLE001 - never break scraping for a bad file
            logger.warning("Could not read proxy file %s: %s", self._proxy_file.name, redact_proxy_text(exc))
        return ""

    def reload(self) -> List[ProxyEndpoint]:
        """Reloads the pool from the environment/file and returns its endpoints."""
        endpoints = parse_proxy_list(self._read_source())
        with self._lock:
            self._endpoints = endpoints
            self._cooldown_until.clear()
            self._index = 0
        if endpoints:
            logger.info(
                "Proxy pool ready: %d Webshare endpoints (%s).",
                len(endpoints),
                ", ".join(endpoint.label for endpoint in endpoints),
            )
        elif self._warn_when_empty and not self._no_proxy_warning_emitted:
            self._no_proxy_warning_emitted = True
            message = (
                "WEBSHARE_PROXIES is empty and proxies.txt was not found. "
                "Scraping will use the direct connection; on Render this can trigger HTTP 429."
            )
            logger.warning(message)
            print(f"[Proxy] WARNING: {message}", flush=True)
        return endpoints

    def next(self) -> Optional[ProxyEndpoint]:
        """Returns the next healthy proxy, rotating on every call."""
        with self._lock:
            if not self._endpoints:
                return None
            now = time.monotonic()
            available = [
                endpoint
                for endpoint in self._endpoints
                if self._cooldown_until.get(endpoint.url, 0.0) <= now
            ]
            if not available:
                # Every proxy was recently blocked; retry them round-robin rather
                # than stalling the scrape forever.
                self._cooldown_until.clear()
                available = list(self._endpoints)
            endpoint = available[self._index % len(available)]
            self._index = (self._index + 1) % len(self._endpoints)
            return endpoint

    def request_kwargs(self, endpoint: Optional[ProxyEndpoint] = None) -> tuple[Optional[ProxyEndpoint], Dict[str, Any]]:
        """Returns an endpoint plus kwargs for ``curl_cffi.requests.get``."""
        endpoint = endpoint if endpoint is not None else self.next()
        if endpoint is None:
            return None, {}
        return endpoint, endpoint.curl_kwargs()

    def mark_failed(self, endpoint: Optional[ProxyEndpoint], reason: str = "request failed") -> None:
        """Temporarily removes a proxy from rotation after 429/403/network errors."""
        if endpoint is None:
            return
        with self._lock:
            self._cooldown_until[endpoint.url] = time.monotonic() + self._cooldown_seconds
        message = f"Proxy {endpoint.label} marked unhealthy: {redact_proxy_text(reason)}. Rotating."
        logger.warning(message)
        print(f"[Proxy] {message}", flush=True)

    def mark_success(self, endpoint: Optional[ProxyEndpoint]) -> None:
        """Clears a proxy's cooldown after a successful response."""
        if endpoint is None:
            return
        with self._lock:
            self._cooldown_until.pop(endpoint.url, None)


_manager: Optional[ProxyManager] = None
_manager_lock = threading.Lock()


def get_proxy_manager() -> ProxyManager:
    """Returns the process-wide proxy manager, creating it on first use."""
    global _manager
    if _manager is None:
        with _manager_lock:
            if _manager is None:
                from config import PROXY_FILE_PATH, WEBSHARE_PROXIES

                _manager = ProxyManager(source=WEBSHARE_PROXIES, proxy_file=PROXY_FILE_PATH)
    return _manager


def reset_proxy_manager() -> None:
    """Forces a reload from the environment (used by tests and admin refresh)."""
    global _manager
    with _manager_lock:
        _manager = None
