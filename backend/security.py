"""
Security helpers: local session auth, Google OAuth verification, Supabase Auth
fallback, admin sessions, and brute-force protection.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import socket
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from fastapi import Header, HTTPException, Request, status
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

from config import ANONYMOUS_LEAD_LIMIT, GOOGLE_CLIENT_ID, PRIMARY_ADMIN_EMAIL
from backend import temp_store, user_store

# Whitelist of verified administrators. Defaults exclusively to PRIMARY_ADMIN_EMAIL.
ADMIN_EMAILS = {PRIMARY_ADMIN_EMAIL}
ADMIN_USERNAME = (os.getenv("ADMIN_USERNAME") or PRIMARY_ADMIN_EMAIL).strip().lower()


# Common disposable / temporary email domains to strictly block (42+ domains)
DISPOSABLE_EMAIL_DOMAINS = {
    "10minutemail.com", "10minutemail.net", "guerrillamail.com", "guerrillamail.net",
    "guerrillamail.org", "guerrillamail.biz", "guerrillamailblock.com",
    "yopmail.com", "yopmail.net", "yopmail.fr",
    "mailinator.com", "mailinator.net", "mailnesia.com", "sharklasers.com",
    "tempmail.com", "tempmail.net", "temp-mail.org", "temp-mail.io",
    "throwawaymail.com", "getairmail.com", "dispostable.com",
    "trashmail.com", "trashmail.net", "mytemp.email", "fakeinbox.com",
    "burnermail.io", "crazymailing.com", "maildrop.cc", "getnada.com",
    "mohmal.com", "emailondeck.com", "mintemail.com", "tempail.com",
    "tempr.email", "discard.email", "example.com", "example.org",
    "example.net", "test.com", "fake.com", "invalid.com", "localhost",
}

WEAK_PASSWORDS = {
    "123456", "1234567", "12345678", "123456789", "1234567890", "password",
    "password1", "qwerty", "qwerty123", "abc123", "111111", "000000", "abcdef",
    "admin123", "letmein", "welcome", "iloveyou", "test123",
}

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
_REPEATED_CHAR_RE = re.compile(r"^(.)\1+$")
_MX_CACHE_TTL_SECONDS = 10 * 60
_domain_mx_cache: Dict[str, Tuple[bool, float]] = {}
_domain_mx_lock = threading.Lock()


def is_disposable_email(email: str) -> bool:
    """Checks if an email uses a disposable / temporary email service."""
    if not email or "@" not in email:
        return True
    domain = email.strip().lower().split("@")[-1]
    if not domain or "." not in domain:
        return True
    return domain in DISPOSABLE_EMAIL_DOMAINS


def is_weak_password(password: str) -> bool:
    """Blocks short, common, or repeated-character passwords."""
    clean = (password or "").strip().lower()
    if len(clean) < 6:
        return True
    if clean in WEAK_PASSWORDS:
        return True
    if _REPEATED_CHAR_RE.match(clean):
        return True
    return False


def verify_real_email_domain(email: str) -> Dict[str, Any]:
    """
    Verifies email syntax, blocks disposable domains, and checks DNS MX records
    (with safe socket fallback if dnspython is unavailable).
    """
    clean = (email or "").strip().lower()
    if not _EMAIL_RE.match(clean):
        return {"valid": False, "reason": "Please enter a valid email address."}
    if is_disposable_email(clean):
        return {"valid": False, "reason": "Temporary or disposable email domains are not permitted."}

    domain = clean.split("@", 1)[1]
    now = time.time()
    with _domain_mx_lock:
        cached = _domain_mx_cache.get(domain)
        if cached and (now - cached[1]) < _MX_CACHE_TTL_SECONDS:
            if cached[0]:
                return {"valid": True}
            return {
                "valid": False,
                "reason": "This email domain has no valid mail server (MX record). Use a real email address.",
            }

    try:
        import dns.exception  # type: ignore
        import dns.resolver  # type: ignore

        resolver = dns.resolver.Resolver()
        resolver.timeout = 3.0
        resolver.lifetime = 3.0
        try:
            answers = resolver.resolve(domain, "MX")
            ok = len(answers) > 0
            with _domain_mx_lock:
                _domain_mx_cache[domain] = (ok, now)
            if not ok:
                return {
                    "valid": False,
                    "reason": "This email domain cannot receive emails (no MX record found).",
                }
            return {"valid": True}
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
            with _domain_mx_lock:
                _domain_mx_cache[domain] = (False, now)
            return {
                "valid": False,
                "reason": "This email domain cannot receive emails (no MX record found).",
            }
        except (dns.exception.Timeout, dns.resolver.NoNameservers, dns.exception.DNSException):
            # DNS unreachable/timed out; fall through to socket fallback
            pass
    except ImportError:
        pass

    # Safe fallback when dnspython is unavailable or DNS UDP is unreachable
    try:
        socket.getaddrinfo(domain, None)
        return {"valid": True}
    except OSError:
        # Both dnspython and socket DNS are unavailable/offline; fail open after
        # syntax + disposable-domain checks so valid users aren't blocked offline.
        return {"valid": True}


def generate_user_uid(verified_email: str) -> str:
    """
    Generates a deterministic cryptographic user identifier from a verified email:
    usr_<sha256(lowercase_email)[:20]>
    Guarantees user uniqueness without revealing plain email in URLs or public logs.
    """
    clean_email = verified_email.strip().lower()
    hashed = hashlib.sha256(clean_email.encode("utf-8")).hexdigest()[:20]
    return f"usr_{hashed}"


def get_client_identifier(request: Request) -> str:
    """
    Extracts the unique client tracking identifier for anonymous quotas.
    Combines client IP (respecting proxy headers) and X-Device-Fingerprint.
    """
    forwarded_for = request.headers.get("x-forwarded-for")
    if forwarded_for:
        client_ip = forwarded_for.split(",")[0].strip()
    elif request.client and request.client.host:
        client_ip = request.client.host
    else:
        client_ip = "127.0.0.1"

    device_fp = request.headers.get("x-device-fingerprint", "").strip()
    if device_fp:
        return f"anon_{device_fp}"

    clean_ip = client_ip.replace(":", "_").replace(".", "_")
    return f"anon_ip_{clean_ip}"


# ---------------------------------------------------------------------------
# Local user auth (persisted in Supabase + SQLite)
# ---------------------------------------------------------------------------

def register_local_user(name: str, email: str, password: str) -> bool:
    return user_store.create_user(name, email, password) is not None


def login_local_user(email: str, password: str) -> Optional[str]:
    user = user_store.verify_user(email, password)
    if not user:
        return None
    return user_store.create_session(user["email"], role="user")


def get_local_user(token: str) -> Optional[Dict[str, Any]]:
    email = user_store.get_session_subject(token, role="user")
    if not email:
        return None
    user = user_store.get_user(email)
    if not user:
        return None
    return {
        "id": user["id"],
        "user_uid": generate_user_uid(email),
        "email": email,
        "full_name": user.get("name") or email.split("@")[0],
        "role": "admin" if email in ADMIN_EMAILS else "user",
        "plan_id": "custom",
        "provider": "local",
        "is_verified": True,
        "email_verified": True,
        "approved": bool(user.get("approved")),
        "daily_limit": int(user.get("daily_limit") or 100),
    }


def is_user_approved(email: str) -> bool:
    return user_store.is_approved(email)


def request_user_approval(email: str) -> None:
    user_store.request_approval(email)


def approve_user(email: str, daily_limit: Optional[int] = None) -> Optional[Dict[str, Any]]:
    return user_store.approve_user(email, daily_limit=daily_limit)


def list_local_users() -> List[Dict[str, Any]]:
    return user_store.list_users()


def list_pending_users() -> List[Dict[str, Any]]:
    return user_store.list_pending_users()


def set_user_limit(email: str, limit: int) -> Optional[Dict[str, Any]]:
    return user_store.set_limit(email, limit)


def get_user_limit(email: str) -> int:
    return user_store.get_limit(email)


# ---------------------------------------------------------------------------
# Token verification
# ---------------------------------------------------------------------------

def verify_auth_token(token: str, supabase_client: Optional[Any] = None) -> Dict[str, Any]:
    """
    Verifies an authentication Bearer token.
    Supports:
    1. Local session tokens (loc_...)
    2. Supabase Auth JWT access tokens
    3. Google OAuth ID tokens
    """
    if not token or not token.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token is missing or empty.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    clean_token = token.strip()
    if clean_token.lower().startswith("bearer "):
        clean_token = clean_token[7:].strip()

    if not clean_token or clean_token.lower() in ("null", "undefined"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token is invalid (received empty or null token). Please sign in.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 1. Local session token
    if clean_token.startswith("loc_"):
        local_user = get_local_user(clean_token)
        if local_user:
            return local_user
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id: Optional[str] = None
    verified_email: Optional[str] = None
    full_name: str = ""
    provider: str = "unknown"
    role: str = "user"
    plan_id: str = "free"
    email_verified: bool = False
    plan_details: Optional[Dict[str, Any]] = None

    # 2. Supabase Auth access token
    if supabase_client is not None:
        try:
            user_resp = supabase_client.auth.get_user(clean_token)
            if user_resp and user_resp.user:
                sb_user = user_resp.user
                user_id = str(sb_user.id)
                verified_email = sb_user.email
                meta = sb_user.user_metadata or {}
                full_name = meta.get("full_name") or meta.get("name") or ""
                provider = sb_user.app_metadata.get("provider", "supabase")
                email_verified = sb_user.email_confirmed_at is not None
        except Exception as sb_err:
            print(f"[AUTH] Supabase get_user failed: {type(sb_err).__name__}: {sb_err}")

    # 3. Google ID token
    if not verified_email:
        try:
            req = google_requests.Request()
            audience = GOOGLE_CLIENT_ID if GOOGLE_CLIENT_ID else None
            id_info = id_token.verify_oauth2_token(clean_token, req, audience=audience)
            issuer = id_info.get("iss", "")
            if issuer not in ("accounts.google.com", "https://accounts.google.com"):
                raise ValueError("Untrusted Google token issuer.")
            if not id_info.get("email_verified", False):
                raise ValueError("Google account email is not verified.")
            verified_email = id_info.get("email")
            full_name = id_info.get("name") or id_info.get("given_name", "")
            provider = "google"
            email_verified = True
        except Exception:
            pass

    if not verified_email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if is_disposable_email(verified_email):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Disposable temporary emails are strictly prohibited. Please sign in with your official account.",
        )

    verified_email = verified_email.strip().lower()
    user_uid = user_id if user_id else generate_user_uid(verified_email)
    is_admin_email = verified_email in ADMIN_EMAILS

    # Mirror external accounts so admin approval still applies to them.
    local_user = user_store.ensure_external_user(
        verified_email,
        name=full_name,
        external_id=user_id or "",
    )

    # Load role / plan from Supabase profiles when available.
    if supabase_client is not None:
        try:
            query = supabase_client.table("profiles").select("*, plans(*)")
            if user_id:
                query = query.eq("id", user_id)
            else:
                query = query.eq("email", verified_email)
            prof_resp = query.limit(1).execute()
            if prof_resp.data:
                prof = prof_resp.data[0]
                user_id = str(prof["id"])
                user_uid = user_id
                role = prof.get("role", "user")
                plan_id = prof.get("plan_id", "free")
                email_verified = prof.get("email_verified", email_verified)
                plan_details = prof.get("plans")
                if is_admin_email and role != "admin":
                    role = "admin"
                elif not is_admin_email and role == "admin":
                    role = "user"
        except Exception as prof_err:
            print(f"[Security] Profile lookup note: {prof_err}")

    return {
        "id": user_id or (local_user or {}).get("id") or user_uid,
        "user_uid": user_uid,
        "email": verified_email,
        "full_name": full_name or (local_user or {}).get("name") or verified_email.split("@")[0],
        "is_verified": email_verified,
        "email_verified": email_verified,
        "role": "admin" if is_admin_email else role,
        "plan_id": plan_id,
        "plan": plan_details,
        "provider": provider,
        "approved": bool((local_user or {}).get("approved")),
        "daily_limit": int((local_user or {}).get("daily_limit") or 100),
    }


def get_current_user_optional(
    authorization: Optional[str] = Header(None),
    supabase_client: Optional[Any] = None,
) -> Optional[Dict[str, Any]]:
    """FastAPI dependency for endpoints that accept both anonymous and logged-in users."""
    if not authorization:
        return None
    try:
        return verify_auth_token(authorization, supabase_client=supabase_client)
    except HTTPException:
        return None


def get_current_user_required(
    authorization: Optional[str] = Header(None),
    supabase_client: Optional[Any] = None,
) -> Dict[str, Any]:
    """FastAPI dependency that enforces an authenticated user."""
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Authorization header. Sign in required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return verify_auth_token(authorization, supabase_client=supabase_client)


# ---------------------------------------------------------------------------
# Admin sessions + brute-force protection
# ---------------------------------------------------------------------------

_admin_attempts: Dict[str, List[float]] = {}
_admin_attempts_lock = threading.Lock()
_ADMIN_MAX_ATTEMPTS = 5
_ADMIN_WINDOW_SECONDS = 15 * 60


def admin_login_allowed(ip: str) -> Tuple[bool, int]:
    now = time.time()
    with _admin_attempts_lock:
        attempts = [
            t for t in _admin_attempts.get(ip, []) if (now - t) < _ADMIN_WINDOW_SECONDS
        ]
        _admin_attempts[ip] = attempts
        if len(attempts) >= _ADMIN_MAX_ATTEMPTS:
            retry_after = int(_ADMIN_WINDOW_SECONDS - (now - attempts[0]))
            return False, max(1, retry_after)
    return True, 0


def record_admin_login_failure(ip: str) -> None:
    with _admin_attempts_lock:
        _admin_attempts.setdefault(ip, []).append(time.time())


def clear_admin_login_failures(ip: str) -> None:
    with _admin_attempts_lock:
        _admin_attempts.pop(ip, None)


# Fix #10: protect the one-time admin bootstrap. While ADMIN_PASSWORD is unset
# the bootstrap endpoint would otherwise stay open forever and the first
# caller (possibly an attacker) could claim admin permanently.
_bootstrap_attempts: Dict[str, List[float]] = {}
_bootstrap_attempts_lock = threading.Lock()
_BOOTSTRAP_MAX_ATTEMPTS = 5
_BOOTSTRAP_ATTEMPT_WINDOW_SECONDS = 60 * 60
_process_start_ts = time.time()


def bootstrap_window_open() -> bool:
    """
    Bootstrap is only allowed during a short window after server start
    (default 30 minutes, set ADMIN_BOOTSTRAP_WINDOW_MINUTES to change;
    a negative value opts out of the window entirely). Restarting the server
    reopens the window if the password still needs to be set.
    """
    if is_admin_password_configured():
        return False
    try:
        minutes = float(os.getenv("ADMIN_BOOTSTRAP_WINDOW_MINUTES", "30"))
    except (TypeError, ValueError):
        minutes = 30.0
    if minutes < 0:
        return True
    return (time.time() - _process_start_ts) <= minutes * 60


def bootstrap_rate_allowed(ip: str) -> Tuple[bool, int]:
    now = time.time()
    with _bootstrap_attempts_lock:
        attempts = [
            t for t in _bootstrap_attempts.get(ip, [])
            if (now - t) < _BOOTSTRAP_ATTEMPT_WINDOW_SECONDS
        ]
        _bootstrap_attempts[ip] = attempts
        if len(attempts) >= _BOOTSTRAP_MAX_ATTEMPTS:
            retry_after = int(_BOOTSTRAP_ATTEMPT_WINDOW_SECONDS - (now - attempts[0]))
            return False, max(1, retry_after)
    return True, 0


def record_bootstrap_failure(ip: str) -> None:
    with _bootstrap_attempts_lock:
        _bootstrap_attempts.setdefault(ip, []).append(time.time())


def clear_bootstrap_failures(ip: str) -> None:
    with _bootstrap_attempts_lock:
        _bootstrap_attempts.pop(ip, None)


def constant_time_equals(left: str, right: str) -> bool:
    return hmac.compare_digest((left or "").encode("utf-8"), (right or "").encode("utf-8"))


def _get_env_admin_password() -> str:
    return (os.getenv("ADMIN_PASSWORD") or "").strip()


def _get_bootstrapped_admin_hash() -> Optional[str]:
    return user_store.get_admin_password_hash() or temp_store.get_admin_password_hash_sync()


def is_admin_password_configured() -> bool:
    """Returns True if ADMIN_PASSWORD env var is set or a one-time bootstrap hash is stored."""
    return bool(_get_env_admin_password() or _get_bootstrapped_admin_hash())


def bootstrap_admin_password(password: str) -> Dict[str, Any]:
    """
    One-time admin password bootstrap when ADMIN_PASSWORD env is unset.
    Stores a PBKDF2-HMAC-SHA256 hash in user_store and temp_store.
    """
    if is_admin_password_configured():
        return {"ok": False, "status": 409, "message": "Admin password is already configured."}
    if not password or len(password) < 8:
        return {"ok": False, "status": 400, "message": "Admin password must be at least 8 characters."}
    if is_weak_password(password):
        return {"ok": False, "status": 400, "message": "Please choose a stronger admin password."}

    pw_hash = user_store.hash_password(password)
    saved = user_store.set_admin_password_hash_once(pw_hash)
    temp_store.set_admin_password_hash_once_sync(pw_hash)
    if not saved:
        return {"ok": False, "status": 409, "message": "Admin password is already configured."}
    return {"ok": True}


def verify_admin_credentials(username: str, password: str) -> bool:
    """Verifies admin username and password against ADMIN_PASSWORD env or bootstrapped hash."""
    expected_user = (os.getenv("ADMIN_USERNAME") or PRIMARY_ADMIN_EMAIL).strip().lower()
    if not constant_time_equals((username or "").strip().lower(), expected_user):
        return False

    env_password = _get_env_admin_password()
    if env_password:
        return constant_time_equals(password or "", env_password)

    stored_hash = _get_bootstrapped_admin_hash()
    if not stored_hash:
        return False
    return user_store.verify_password(password or "", stored_hash)


def issue_admin_token() -> str:
    return user_store.create_session("admin", role="admin", days=7)


def is_admin_token(token: str) -> bool:
    return user_store.get_session_subject(token, role="admin") == "admin"


def require_admin_user(
    authorization: Optional[str] = Header(None),
    supabase_client: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    FastAPI dependency that enforces an Admin user role.
    Supports both local admin username/password sessions and Supabase admin users.
    """
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ", 1)[1].strip()
        if token.startswith("adm_") and is_admin_token(token):
            return {"id": "admin", "email": "admin", "role": "admin"}

    user = get_current_user_required(authorization, supabase_client=supabase_client)
    user_role = user.get("role")
    user_email = (user.get("email") or "").strip().lower()

    # Strict Double-Lock: Role MUST be "admin" AND email MUST be in ADMIN_EMAILS
    if user_role != "admin" or user_email not in ADMIN_EMAILS:
        print(f"[SECURITY ALERT] Unauthorized admin access attempt blocked: email='{user_email}', role='{user_role}'")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Admin access strictly prohibited. Only verified system owners are authorized.",
        )
    return user


# ---------------------------------------------------------------------------
# Separate Sensitive Vault Password & Short-Lived Session Tokens
# ---------------------------------------------------------------------------

_SENSITIVE_TOKEN_TTL_SECONDS = 30 * 60  # 30 minutes
_SENSITIVE_MAX_ATTEMPTS = 5
_SENSITIVE_WINDOW_SECONDS = 15 * 60
_sensitive_sessions: Dict[str, float] = {}
_sensitive_sessions_lock = threading.Lock()
_sensitive_attempts: Dict[str, List[float]] = {}
_sensitive_attempts_lock = threading.Lock()


def _get_env_sensitive_password() -> str:
    return (os.getenv("ADMIN_SENSITIVE_PASSWORD") or "").strip()


def is_sensitive_password_configured() -> bool:
    """Returns True if a separate Sensitive Vault password is set (in DB or env)."""
    return bool(temp_store.get_sensitive_password_hash_sync() or _get_env_sensitive_password())


def sensitive_rate_allowed(ip: str) -> Tuple[bool, int]:
    now = time.time()
    with _sensitive_attempts_lock:
        attempts = [
            t for t in _sensitive_attempts.get(ip, [])
            if (now - t) < _SENSITIVE_WINDOW_SECONDS
        ]
        _sensitive_attempts[ip] = attempts
        if len(attempts) >= _SENSITIVE_MAX_ATTEMPTS:
            retry_after = int(_SENSITIVE_WINDOW_SECONDS - (now - attempts[0]))
            return False, max(1, retry_after)
    return True, 0


def record_sensitive_failure(ip: str) -> None:
    with _sensitive_attempts_lock:
        _sensitive_attempts.setdefault(ip, []).append(time.time())


def clear_sensitive_failures(ip: str) -> None:
    with _sensitive_attempts_lock:
        _sensitive_attempts.pop(ip, None)


def verify_sensitive_password(password: str) -> bool:
    """Verifies the separate Sensitive Vault password (DB hash takes precedence over env)."""
    stored_hash = temp_store.get_sensitive_password_hash_sync()
    if stored_hash:
        return user_store.verify_password(password or "", stored_hash)
    env_pw = _get_env_sensitive_password()
    if env_pw:
        return constant_time_equals(password or "", env_pw)
    return False


def setup_sensitive_password(password: str) -> Dict[str, Any]:
    """One-time setup for the separate Sensitive Vault password (only when unset)."""
    if is_sensitive_password_configured():
        return {"ok": False, "status": 409, "message": "Sensitive vault password is already set."}
    clean = (password or "").strip()
    if len(clean) < 8:
        return {"ok": False, "status": 400, "message": "Sensitive password must be at least 8 characters."}
    if is_weak_password(clean):
        return {"ok": False, "status": 400, "message": "Please choose a stronger sensitive password."}
    pw_hash = user_store.hash_password(clean)
    temp_store.set_sensitive_password_hash_sync(pw_hash)
    return {"ok": True}


def change_sensitive_password(current_password: str, new_password: str) -> Dict[str, Any]:
    """Rotates the separate Sensitive Vault password and revokes active vault sessions."""
    if not verify_sensitive_password(current_password):
        return {"ok": False, "status": 401, "message": "Current sensitive password is incorrect."}
    clean = (new_password or "").strip()
    if len(clean) < 8:
        return {"ok": False, "status": 400, "message": "New sensitive password must be at least 8 characters."}
    if is_weak_password(clean):
        return {"ok": False, "status": 400, "message": "Please choose a stronger sensitive password."}
    pw_hash = user_store.hash_password(clean)
    temp_store.set_sensitive_password_hash_sync(pw_hash)
    with _sensitive_sessions_lock:
        _sensitive_sessions.clear()
    return {"ok": True}


def issue_sensitive_token() -> Tuple[str, int]:
    """Issues a short-lived Sensitive Vault token (30 minutes TTL)."""
    token = f"svt_{secrets.token_urlsafe(32)}"
    expires_at = time.time() + _SENSITIVE_TOKEN_TTL_SECONDS
    with _sensitive_sessions_lock:
        # Prune expired tokens
        now = time.time()
        expired = [k for k, exp in _sensitive_sessions.items() if exp <= now]
        for k in expired:
            _sensitive_sessions.pop(k, None)
        _sensitive_sessions[token] = expires_at
    return token, _SENSITIVE_TOKEN_TTL_SECONDS


def revoke_sensitive_token(token: Optional[str]) -> None:
    if not token:
        return
    with _sensitive_sessions_lock:
        _sensitive_sessions.pop(token.strip(), None)


def is_sensitive_token_valid(token: Optional[str]) -> bool:
    if not token or not token.startswith("svt_"):
        return False
    now = time.time()
    with _sensitive_sessions_lock:
        exp = _sensitive_sessions.get(token.strip())
        if not exp:
            return False
        if exp <= now:
            _sensitive_sessions.pop(token.strip(), None)
            return False
        return True


def require_sensitive_admin(
    authorization: Optional[str] = Header(None),
    x_sensitive_token: Optional[str] = Header(None, alias="X-Sensitive-Token"),
    supabase_client: Optional[Any] = None,
) -> Dict[str, Any]:
    """Double-lock: requires BOTH valid Admin auth AND an unlocked Sensitive Vault token."""
    user = require_admin_user(authorization, supabase_client=supabase_client)
    if not is_sensitive_token_valid(x_sensitive_token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Sensitive vault is locked. Enter your sensitive password to access these controls.",
        )
    return user


# ---------------------------------------------------------------------------
# 2-Step Verification (Email OTP via Resend) for Admin Login & Sensitive Vault
# ---------------------------------------------------------------------------

_OTP_TTL_SECONDS = 5 * 60  # 5 minutes
_OTP_MAX_ATTEMPTS = 5
_otp_challenges: Dict[str, Dict[str, Any]] = {}
_otp_lock = threading.Lock()


def is_2fa_bypassed_by_env() -> bool:
    """Emergency server-side escape hatch (set ADMIN_2FA_DISABLE=1 in VM .env if locked out)."""
    return (os.getenv("ADMIN_2FA_DISABLE") or "").strip() == "1"


def mask_email_for_display(email: str) -> str:
    clean = (email or "").strip()
    if "@" not in clean:
        return "***"
    local, domain = clean.split("@", 1)
    if len(local) <= 2:
        return f"{local[0]}***@{domain}"
    return f"{local[:2]}***@{domain}"


def _hash_otp(challenge_id: str, code: str) -> str:
    return hashlib.sha256(f"{challenge_id}:{code}".encode("utf-8")).hexdigest()


def create_otp_challenge(purpose: str, target_email: str) -> Tuple[str, str, int]:
    """
    Creates a single-use, 5-minute, purpose-bound 6-digit OTP challenge.
    Stores ONLY the SHA-256 hash of the code in memory.
    """
    challenge_id = f"otp_{secrets.token_urlsafe(24)}"
    code = f"{secrets.randbelow(1_000_000):06d}"
    now = time.time()
    with _otp_lock:
        # Prune expired challenges
        expired = [k for k, v in _otp_challenges.items() if v["expires_at"] <= now]
        for k in expired:
            _otp_challenges.pop(k, None)
        _otp_challenges[challenge_id] = {
            "purpose": purpose,
            "target_email": target_email,
            "code_hash": _hash_otp(challenge_id, code),
            "expires_at": now + _OTP_TTL_SECONDS,
            "attempts": 0,
        }
    return challenge_id, code, _OTP_TTL_SECONDS


def verify_otp_challenge(challenge_id: str, code: str, expected_purpose: str) -> Tuple[bool, str]:
    """
    Verifies a 6-digit OTP challenge with constant-time hash comparison,
    purpose isolation, attempt capping, and immediate consumption on success.
    """
    cid = (challenge_id or "").strip()
    clean_code = re.sub(r"\s+", "", str(code or ""))
    if not cid or not re.match(r"^\d{6}$", clean_code):
        return False, "Please enter a valid 6-digit verification code."

    now = time.time()
    with _otp_lock:
        entry = _otp_challenges.get(cid)
        if not entry:
            return False, "Verification code expired or invalid. Please request a new code."
        if entry["expires_at"] <= now:
            _otp_challenges.pop(cid, None)
            return False, "Verification code has expired. Please sign in again."
        if entry["purpose"] != expected_purpose:
            return False, "Verification code does not match this action."

        entry["attempts"] += 1
        expected_hash = entry["code_hash"]
        actual_hash = _hash_otp(cid, clean_code)
        if hmac.compare_digest(expected_hash, actual_hash):
            _otp_challenges.pop(cid, None)  # Single-use: consume immediately
            return True, "Verified"

        if entry["attempts"] >= _OTP_MAX_ATTEMPTS:
            _otp_challenges.pop(cid, None)  # Burn challenge after 5 wrong guesses
            return False, "Too many incorrect codes. Please start again to request a new code."

        left = _OTP_MAX_ATTEMPTS - entry["attempts"]
        return False, f"Incorrect verification code. {left} attempt(s) remaining."
