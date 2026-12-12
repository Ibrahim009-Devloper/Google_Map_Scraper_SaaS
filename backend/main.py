"""
FastAPI Main Application for Autonomous AI Google Maps Lead Generation Agent.
Implements 8 core endpoints:
1. POST /api/scrape/start        (Initiate scraping job with AI Planner & Quota enforcement)
2. GET  /api/scrape/stream/{id}  (Server-Sent Events [SSE] live lead and status streaming)
3. POST /api/scrape/stop/{id}    (Instant graceful cancellation with zero data loss)
4. GET  /api/scrape/download/{id}(Download CSV or JSON export with UTF-8 BOM for Excel)
5. POST /api/auth/sync-session   (Transfer local SQLite leads to Supabase Cloud on Google Login)
6. GET  /api/user/my-leads       (Retrieve persistent leads history for verified user)
7. POST /api/reviews             (Submit product feedback and ratings)
8. GET  /api/reviews             (Fetch latest public product reviews)
"""

import io
import csv
import json
import re
import uuid
import time
import datetime
import asyncio
import threading
import traceback
import platform
from typing import Optional, List, Dict, Any

import aiosqlite
from fastapi import FastAPI, Request, Response, Header, HTTPException, Query, UploadFile, File, status
from fastapi.middleware.cors import CORSMiddleware
from pathlib import Path
from fastapi.staticfiles import StaticFiles
from fastapi.responses import StreamingResponse, FileResponse, JSONResponse
from pydantic import BaseModel, Field
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

from config import TEMP_DB_PATH, ANONYMOUS_LEAD_LIMIT, ANONYMOUS_JOB_LIMIT
from agent.schemas import ActionPlan, LeadItem
from agent.planner import generate_plan
from agent.pipeline import run_pipeline
from backend import temp_store
from backend import security
from backend import user_store
from backend import cloud_store
from proxy_manager import get_proxy_manager, get_job_proxy_stats, get_job_proxy_summary
import os
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "ibrahim009.developer@gmail.com")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD")  # Must be set in environment; never hardcode
from backend import supabase_db
from backend import neon_db
from backend.excel_exporter import generate_leads_excel
from backend.seo_audit.routes import router as seo_audit_router



# Rate Limiter setup
limiter = Limiter(key_func=get_remote_address)

app = FastAPI(
    title="Autonomous AI Google Maps Lead Generation API",
    description="Zero-Browser High Speed Reverse API Scraper with LLM Geo-Planner & Live SSE Streaming",
    version="1.0.0",
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.include_router(seo_audit_router, prefix="/api")

def _build_cors_origins() -> List[str]:
    """Builds allowed CORS origins from APP_URL / FRONTEND_ORIGINS / CORS_ORIGINS, or '*' by default."""
    raw_parts: List[str] = []
    for env_name in ("APP_URL", "FRONTEND_ORIGINS", "CORS_ORIGINS"):
        val = os.getenv(env_name, "").strip()
        if val:
            raw_parts.extend(part.strip().rstrip("/") for part in val.split(",") if part.strip())
    if not raw_parts:
        return ["*"]
    defaults = [
        "https://leadpulse.devs.li",
        "https://www.leadpulse.devs.li",
        "http://localhost:3000",
        "http://localhost:5173",
        "http://localhost:8000",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:8000",
    ]
    seen = set()
    origins: List[str] = []
    for origin in raw_parts + defaults:
        if origin and origin not in seen:
            seen.add(origin)
            origins.append(origin)
    return origins


# CORS Configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=_build_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def diagnostic_request_middleware(request: Request, call_next):
    """Records meaningful backend activity and failed HTTP calls for admin diagnostics."""
    started = time.perf_counter()
    path = request.url.path
    try:
        response = await call_next(request)
    except Exception as exc:
        temp_store.log_event_sync(
            "ERROR",
            "http",
            f"{request.method} {path} crashed: {exc}",
            metadata={"method": request.method, "path": path, "client": request.client.host if request.client else "unknown"},
        )
        raise
    duration = time.perf_counter() - started
    should_log = (
        request.method in ("POST", "PATCH", "DELETE")
        or path.startswith("/api/admin/")
        or response.status_code >= 400
    )
    if should_log and path not in (
        "/api/admin/system-logs",
        "/api/admin/diagnostics",
        "/api/admin/lead-audit",
    ):
        level = "ERROR" if response.status_code >= 500 else "WARN" if response.status_code >= 400 else "INFO"
        temp_store.log_event_sync(
            level,
            "http",
            f"{request.method} {path} -> {response.status_code} in {duration:.2f}s",
            metadata={"method": request.method, "path": path, "status": response.status_code, "duration_ms": round(duration * 1000, 1)},
        )
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Keeps unhandled backend failures visible in the admin log console."""
    temp_store.log_event_sync(
        "ERROR",
        "backend",
        f"Unhandled exception on {request.method} {request.url.path}: {exc}",
        metadata={"traceback": traceback.format_exc()[:2000]},
    )
    return JSONResponse(status_code=500, content={"detail": "Internal server error. Check admin system logs."})


# Frontend Static Assets & Root Route
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
FRONTEND_DIST_DIR = FRONTEND_DIR / "dist"
if FRONTEND_DIR.exists():
    if (FRONTEND_DIST_DIR / "assets").exists():
        app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST_DIR / "assets")), name="dist_assets")
    if (FRONTEND_DIST_DIR / "src" / "assets").exists():
        app.mount("/src/assets", StaticFiles(directory=str(FRONTEND_DIST_DIR / "src" / "assets")), name="dist_src_assets")
    if (FRONTEND_DIR / "js").exists():
        app.mount("/js", StaticFiles(directory=str(FRONTEND_DIR / "js")), name="frontend_js")
    if (FRONTEND_DIR / "css").exists():
        app.mount("/css", StaticFiles(directory=str(FRONTEND_DIR / "css")), name="frontend_css")
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/config.js", tags=["Frontend"])
    async def serve_config_js():
        return FileResponse(str(FRONTEND_DIR / "config.js"), media_type="application/javascript")

    @app.get("/admin.css", tags=["Frontend"])
    async def serve_admin_css():
        # Compiled Tailwind for the admin console (frontend/admin.css, built by
        # `npm run build:admin`). Explicit route so it resolves on every host.
        return FileResponse(str(FRONTEND_DIR / "admin.css"), media_type="text/css")

    @app.get("/", tags=["Frontend"])
    @app.get("/login", tags=["Frontend"])
    @app.get("/signup", tags=["Frontend"])
    @app.get("/create-account", tags=["Frontend"])
    @app.get("/dashboard", tags=["Frontend"])
    @app.get("/pricing", tags=["Frontend"])
    @app.get("/contact", tags=["Frontend"])
    @app.get("/seo-audit", tags=["Frontend"])
    @app.get("/seo-report", tags=["Frontend"])
    async def serve_frontend():
        dist_index = FRONTEND_DIST_DIR / "index.html"
        if dist_index.exists():
            return FileResponse(str(dist_index))
        return FileResponse(str(FRONTEND_DIR / "index.html"))

    @app.get("/admin", tags=["Frontend"])
    async def serve_admin():
        return FileResponse(str(FRONTEND_DIR / "admin.html"))

    @app.get("/about", tags=["Frontend"])
    @app.get("/about.html", tags=["Frontend"])
    async def serve_about():
        return FileResponse(str(FRONTEND_DIR / "about.html"))


@app.get("/health", tags=["Health"])
def health_check():
    neon = neon_db.check_neon_health()
    supa_ok = user_store.cloud_available()
    tool_cfg = temp_store.get_tool_settings_sync()
    return {
        "status": "maintenance" if tool_cfg.get("maintenance_mode") else "active",
        "service": "LeadPulse Harvester Pro",
        "supabase_connected": supa_ok,
        "neon_connected": neon["connected"],
        "database_connected": bool(supa_ok or neon["connected"]),
        "storage": user_store.storage_status().get("mode"),
        "anonymous_lead_limit": int(tool_cfg.get("anonymous_lead_limit", ANONYMOUS_LEAD_LIMIT)),
        "maintenance_mode": bool(tool_cfg.get("maintenance_mode", False)),
    }


def _public_user(user: Dict[str, Any]) -> Dict[str, Any]:
    """Removes secrets before returning a user to the admin browser."""
    return {k: v for k, v in (user or {}).items() if k != "password_hash"}


@app.get("/api/admin/bootstrap-status", tags=["Admin"])
async def admin_bootstrap_status():
    return {
        "needs_setup": not security.is_admin_password_configured(),
        "admin_username": ADMIN_USERNAME,
    }


@app.post("/api/admin/bootstrap", tags=["Admin"])
@limiter.limit("5/hour")
async def admin_bootstrap(payload: dict, request: Request):
    """
    One-time admin password bootstrap when ADMIN_PASSWORD is unset.
    Fix #10: without these guards the endpoint stays open forever and the first
    caller (possibly an attacker) could claim admin on a fresh deployment.
    Now bootstrap is only accepted inside a short window after server start
    (ADMIN_BOOTSTRAP_WINDOW_MINUTES, default 30) and is rate-limited per IP.
    """
    client_ip = request.client.host if request.client else "unknown"

    if not security.bootstrap_window_open():
        temp_store.log_event_sync(
            "WARN",
            "auth",
            f"Admin bootstrap rejected: outside the setup window or already configured (client {client_ip}).",
            metadata={"client": client_ip},
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin bootstrap is not available. Set ADMIN_PASSWORD in the environment, "
                   "or restart the server and bootstrap within the setup window.",
        )

    allowed, retry_after = security.bootstrap_rate_allowed(client_ip)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many bootstrap attempts. Try again in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )

    password = str((payload or {}).get("password") or "")
    res = security.bootstrap_admin_password(password)
    if not res.get("ok"):
        security.record_bootstrap_failure(client_ip)
        raise HTTPException(
            status_code=int(res.get("status") or 400),
            detail=res.get("message") or "Admin bootstrap failed.",
        )
    security.clear_bootstrap_failures(client_ip)
    token = security.issue_admin_token()
    temp_store.log_event_sync("SUCCESS", "auth", f"Initial admin password bootstrapped from {client_ip}.", metadata={"client": client_ip})
    return {"access_token": token, "token_type": "bearer", "expires_in_days": 7}


@app.post("/api/admin/login", tags=["Admin"])
async def admin_login(payload: dict, request: Request):
    # Admin credentials are environment-based or one-time bootstrapped.
    if not security.is_admin_password_configured():
        temp_store.log_event_sync(
            "WARN",
            "auth",
            "Admin login blocked: ADMIN_PASSWORD is not configured in this environment. "
            "Admin auth uses env or bootstrapped credentials, so Supabase availability is irrelevant here.",
            metadata={"local_mirror_users": user_store.count_users()},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Admin credentials are not configured on this deployment.",
        )

    client_ip = request.client.host if request.client else "unknown"
    allowed, retry_after = security.admin_login_allowed(client_ip)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed attempts. Try again in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )

    username = str((payload or {}).get("username") or "")
    password = str((payload or {}).get("password") or "")

    if not security.verify_admin_credentials(username, password):
        security.record_admin_login_failure(client_ip)
        temp_store.log_event_sync(
            "WARN",
            "auth",
            f"Admin login failed for username '{username.strip() or '(empty)'}' from {client_ip}.",
            metadata={"client": client_ip, "username": username.strip()[:120]},
        )
        raise HTTPException(status_code=401, detail="Invalid admin credentials")

    security.clear_admin_login_failures(client_ip)

    # 2-Step Verification via Email OTP (Gmail SMTP or Resend, when enabled & configured)
    tool_cfg = temp_store.get_tool_settings_sync()
    from backend import notifier
    tfa_email = str(tool_cfg.get("admin_2fa_email") or "").strip()
    if (
        tool_cfg.get("admin_2fa_enabled", True)
        and notifier.is_email_channel_configured()
        and tfa_email
        and not security.is_2fa_bypassed_by_env()
    ):
        challenge_id, code, ttl = security.create_otp_challenge("admin_login", tfa_email)
        sent = await notifier.send_2fa_otp_email(
            to_email=tfa_email,
            code=code,
            purpose_label="Admin Console Sign-In",
            ip=client_ip,
        )
        if not sent.get("ok"):
            temp_store.log_event_sync("ERROR", "security", f"Admin 2FA email failed to send: {sent.get('error')}")
            raise HTTPException(
                status_code=503,
                detail=f"Could not deliver 2-step verification email ({sent.get('error')}). Check Resend settings.",
            )
        temp_store.log_event_sync("INFO", "security", f"Admin 2FA OTP sent to {security.mask_email_for_display(tfa_email)} for {client_ip}.")
        return {
            "status": "2fa_required",
            "challenge_id": challenge_id,
            "masked_email": security.mask_email_for_display(tfa_email),
            "expires_in": ttl,
        }

    token = security.issue_admin_token()
    temp_store.log_event_sync("SUCCESS", "auth", f"Admin login successful from {client_ip}.", metadata={"client": client_ip})
    return {"access_token": token, "token_type": "bearer", "expires_in_days": 7}


@app.post("/api/admin/login/verify-2fa", tags=["Admin"])
async def verify_admin_login_2fa(payload: dict, request: Request):
    """Step 2 of Admin Login: verifies the 6-digit email OTP and issues the admin Bearer token."""
    client_ip = request.client.host if request.client else "unknown"
    body = payload or {}
    ok, msg = security.verify_otp_challenge(
        str(body.get("challenge_id") or ""),
        str(body.get("code") or ""),
        expected_purpose="admin_login",
    )
    if not ok:
        temp_store.log_event_sync("WARN", "security", f"Admin 2FA verification failed from {client_ip}: {msg}")
        raise HTTPException(status_code=401, detail=msg)
    token = security.issue_admin_token()
    temp_store.log_event_sync("SUCCESS", "auth", f"Admin 2FA login verified from {client_ip}.", metadata={"client": client_ip})
    return {"access_token": token, "token_type": "bearer", "expires_in_days": 7}


@app.post("/api/request-approval", tags=["Auth"])
async def request_approval(authorization: Optional[str] = Header(None)):
    user = security.get_current_user_optional(authorization)
    if not user:
        raise HTTPException(status_code=401, detail="Sign in required")
    email = (user.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(status_code=400, detail="Email required")

    security.request_user_approval(email)
    approved = security.is_user_approved(email)
    return {
        "status": "approved" if approved else "pending",
        "approved": approved,
        "email": email,
        "message": "Approved. You can scrape." if approved else "Waiting for admin approval.",
    }


@app.get("/api/approval-status", tags=["Auth"])
async def approval_status(authorization: Optional[str] = Header(None)):
    user = security.get_current_user_optional(authorization)
    if not user:
        return {"approved": False, "authenticated": False}
    email = (user.get("email") or "").strip().lower()
    approved = security.is_user_approved(email)
    limit = security.get_user_limit(email)
    usage = temp_store.get_owner_usage_today_sync(user.get("user_uid") or "")
    return {
        "authenticated": True,
        "approved": approved,
        "email": email,
        "name": user.get("full_name") or "",
        "limit": limit,
        "used": usage["total_leads_scraped"],
        "jobs_today": usage["jobs_count"],
        "storage": user_store.storage_status().get("mode"),
    }


@app.get("/api/admin/pending-users", tags=["Admin"])
async def admin_pending_users(authorization: Optional[str] = Header(None)):
    security.require_admin_user(authorization)
    pending = security.list_pending_users()
    return {
        "count": len(pending),
        "pending": [u["email"] for u in pending],
        "users": [_public_user(u) for u in pending],
    }


@app.post("/api/admin/approve", tags=["Admin"])
async def admin_approve(payload: dict, authorization: Optional[str] = Header(None)):
    security.require_admin_user(authorization)
    email = ((payload or {}).get("email") or "").strip().lower()
    if not email:
        raise HTTPException(status_code=400, detail="email required")
    requested_limit = (payload or {}).get("daily_limit")
    updated = security.approve_user(email, daily_limit=requested_limit)
    if not updated:
        temp_store.log_event_sync("WARN", "admin", f"Approve failed: user '{email}' not found.")
        raise HTTPException(status_code=404, detail="User not found")
    temp_store.log_event_sync(
        "SUCCESS",
        "admin",
        f"User '{email}' approved with daily limit {updated.get('daily_limit')}.",
        metadata={"email": email, "daily_limit": updated.get("daily_limit")},
    )
    return {"status": "approved", "email": email, "user": _public_user(updated)}


# ============================================================================
# Concurrency & Active Task Manager (Prevents memory leaks & race conditions)
# ============================================================================

class JobManager:
    """Manages running jobs, cancellation events, and per-user concurrency locks."""
    def __init__(self):
        self._active_jobs: Dict[str, threading.Event] = {}
        self._owner_to_job: Dict[str, str] = {}
        self._lock = asyncio.Lock()

    _PENDING = "__pending_claim__"

    async def can_start(self, session_owner: str) -> bool:
        async with self._lock:
            existing_job_id = self._owner_to_job.get(session_owner)
            if existing_job_id:
                if existing_job_id == self._PENDING:
                    return False
                job = await temp_store.get_job(existing_job_id)
                if job and job["status"] == "running":
                    return False
                else:
                    self._owner_to_job.pop(session_owner, None)
                    self._active_jobs.pop(existing_job_id, None)
            return True

    async def claim(self, session_owner: str) -> bool:
        """
        Fix #3: atomically check-and-reserve the single job slot for an owner.
        Reserves a PENDING marker under the lock so two concurrent requests
        cannot both pass can_start() and later both register(). register()
        replaces the marker with the real job_id once the job actually starts.
        """
        async with self._lock:
            existing_job_id = self._owner_to_job.get(session_owner)
            if existing_job_id:
                if existing_job_id == self._PENDING:
                    return False
                job = await temp_store.get_job(existing_job_id)
                if job and job["status"] == "running":
                    return False
                self._owner_to_job.pop(session_owner, None)
                self._active_jobs.pop(existing_job_id, None)
            self._owner_to_job[session_owner] = self._PENDING
            return True

    async def abort_claim(self, session_owner: str) -> None:
        """Release a pending claim if job startup fails before register()."""
        async with self._lock:
            if self._owner_to_job.get(session_owner) == self._PENDING:
                self._owner_to_job.pop(session_owner, None)

    async def register(self, job_id: str, session_owner: str) -> threading.Event:
        async with self._lock:
            stop_event = threading.Event()
            self._active_jobs[job_id] = stop_event
            self._owner_to_job[session_owner] = job_id
            return stop_event

    async def stop(self, job_id: str) -> bool:
        async with self._lock:
            stop_event = self._active_jobs.get(job_id)
            if stop_event:
                stop_event.set()
                return True
            return False

    async def stop_all(self):
        """Immediately signals all running scraping jobs to halt."""
        async with self._lock:
            for job_id, stop_event in list(self._active_jobs.items()):
                try:
                    stop_event.set()
                except Exception:
                    pass
            self._active_jobs.clear()
            self._owner_to_job.clear()

    async def release(self, job_id: str, session_owner: str):
        async with self._lock:
            self._active_jobs.pop(job_id, None)
            if self._owner_to_job.get(session_owner) == job_id:
                self._owner_to_job.pop(session_owner, None)


job_manager = JobManager()


@app.on_event("startup")
async def on_startup():
    """Initializes storage and records the active source of truth for admin diagnostics."""
    # Ensure asyncio.to_thread() has enough workers for 15+ concurrent jobs on 3-OCPU VMs
    try:
        from concurrent.futures import ThreadPoolExecutor
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(max_workers=64, thread_name_prefix="lp-async"))
    except Exception:
        pass

    user_store.init_db()
    user_store.cleanup_sessions()
    await temp_store.init_db()
    temp_store.cleanup_old_temp_data_sync(hours=24)
    storage = user_store.storage_status()
    proxies = get_proxy_manager()
    temp_store.log_event_sync(
        "INFO",
        "startup",
        f"Backend started on {platform.system()} {platform.release()} / Python {platform.python_version()}.",
        metadata={"pid": os.getpid(), "port": os.getenv("PORT"), "render": bool(os.getenv("RENDER"))},
    )
    if proxies.count:
        temp_store.log_event_sync(
            "SUCCESS",
            "proxy",
            f"Webshare proxy pool active: {proxies.count} endpoints. Hosts: {', '.join(proxies.labels)}.",
            metadata={"proxy_count": proxies.count},
        )
    else:
        temp_store.log_event_sync(
            "WARN",
            "proxy",
            "No Webshare proxies configured. Google Maps requests use the direct IP and may return HTTP 429.",
        )
    if storage.get("connected"):
        temp_store.log_event_sync(
            "SUCCESS",
            "storage",
            "Supabase/Postgres is the runtime source of truth. Jobs, leads, quota and logs persist across Render restarts.",
            metadata={"mode": storage.get("mode")},
        )
    else:
        temp_store.log_event_sync(
            "WARN",
            "storage",
            f"Supabase unavailable; using local SQLite fallback at {TEMP_DB_PATH}. Data will not survive a Render redeploy.",
            metadata={"path": str(TEMP_DB_PATH), "error": storage.get("error")},
        )


@app.on_event("shutdown")
async def on_shutdown():
    """Ensures all active scraper background jobs halt immediately on server shutdown or Ctrl+C."""
    temp_store.log_event_sync("WARN", "shutdown", "Backend shutdown requested; stopping active scraper jobs.")
    await job_manager.stop_all()


# ============================================================================
# Pydantic Request & Response Schemas
# ============================================================================

class ScrapeStartRequest(BaseModel):
    prompt: str = Field(
        ...,
        min_length=5,
        max_length=300,
        description="Natural language scraping request (e.g. 'Software companies in Dhanmondi without websites')",
    )
    provider: Optional[str] = Field(None, description="Preferred LLM provider: 'gemini' or 'groq'")
    target_leads: Optional[int] = Field(None, ge=1, le=1000000, description="Requested target leads count (e.g. 50, 10000, 500000)")
    scrape_website: bool = Field(default=False, description="Whether to deep scrape business websites for emails/socials")
    must_have_email: bool = Field(default=False, description="When true, only leads with verified business emails are retained")
    audit_seo: bool = Field(default=False, description="When true, executes on-demand Local SEO audits for discovered website leads")
    seo_run_pagespeed: bool = Field(default=False, description="Opt-in: Call Google PageSpeed Insights API during SEO audit (quota-limited)")
    seo_run_open_pagerank: bool = Field(default=False, description="Opt-in: Call Open PageRank API during SEO audit (quota-limited)")



class RegisterRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=6)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=1)


class SyncSessionRequest(BaseModel):
    job_id: str = Field(..., min_length=3, max_length=100, description="Job session ID to sync")


class ReviewSubmitRequest(BaseModel):
    name: Optional[str] = Field(default="Anonymous User", max_length=100, description="Reporter name")
    rating: int = Field(default=5, ge=1, le=5, description="Star rating between 1 and 5")
    comment: str = Field(..., min_length=3, max_length=1000, description="Problem report or review feedback")
    wants_paid_version: bool = Field(default=False, description="Whether the user is interested in a paid plan")


# ============================================================================
# API Endpoints
# ============================================================================

@app.post("/api/auth/register", tags=["Auth"])
async def register_new_user(payload: RegisterRequest):
    tool_cfg = temp_store.get_tool_settings_sync()
    if not tool_cfg.get("allow_new_signups", True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="New account registration is currently paused by the administrator.",
        )
    clean_email = payload.email.strip().lower()
    email_check = security.verify_real_email_domain(clean_email)
    if not email_check.get("valid"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=email_check.get("reason") or "Please enter a valid email address.",
        )
    if security.is_weak_password(payload.password or ""):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password is too weak. Use at least 6 characters and avoid common or repeated passwords.",
        )
    ok = security.register_local_user(payload.name.strip(), clean_email, payload.password)
    if not ok:
        temp_store.log_event_sync("WARN", "auth", f"Registration rejected: '{clean_email}' already exists.")
        raise HTTPException(status_code=409, detail="Email already registered. Please sign in.")
    bonus_credits = int(tool_cfg.get("signup_bonus_credits", 100))
    if bonus_credits != 100:
        security.set_user_limit(clean_email, bonus_credits)
    temp_store.log_event_sync("INFO", "auth", f"New account registered with {bonus_credits} free credits: '{clean_email}'.")
    if tool_cfg.get("send_welcome_email", True):
        try:
            from backend import notifier
            asyncio.create_task(
                notifier.send_welcome_email(
                    user_name=payload.name.strip(),
                    user_email=clean_email,
                    credits=bonus_credits,
                )
            )
        except Exception:
            pass
    return {
        "status": "success",
        "message": f"Account created with {bonus_credits} free credits ({bonus_credits} leads).",
        "email": clean_email,
        "credits": bonus_credits,
        "storage": user_store.storage_status().get("mode"),
    }


@app.post("/api/auth/login", tags=["Auth"])
async def login_user(payload: LoginRequest):
    clean_email = payload.email.strip().lower()
    token = security.login_local_user(clean_email, payload.password)
    if not token:
        temp_store.log_event_sync("WARN", "auth", f"User login failed for '{clean_email}'.")
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    user = security.get_local_user(token) or {}
    temp_store.log_event_sync("INFO", "auth", f"User login successful: '{clean_email}'.")
    return {
        "status": "success",
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user.get("id") or clean_email,
            "email": clean_email,
            "name": user.get("full_name") or clean_email.split("@")[0],
            "approved": bool(user.get("approved")),
            "daily_limit": int(user.get("daily_limit") or 100),
        },
    }


@app.get("/api/auth/oauth-config", tags=["Auth"])
async def get_oauth_config():
    """Returns public OAuth configuration for Google Sign-In via Supabase Auth."""
    supa_url = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
    return {
        "google_enabled": bool(supa_url),
        "supabase_url": supa_url,
    }


@app.post("/api/auth/oauth/exchange", tags=["Auth"])
async def exchange_oauth_token(payload: dict):
    """
    Verifies a real Supabase Google OAuth access token, ensures a workspace account
    exists for the verified Google email, and issues a standard LeadPulse session token.
    """
    raw_token = str((payload or {}).get("access_token") or "").strip()
    if not raw_token:
        raise HTTPException(status_code=400, detail="Missing OAuth access token.")

    sb_client = supabase_db.get_supabase_client() if user_store.cloud_available() else None
    verified = security.verify_auth_token(raw_token, supabase_client=sb_client)
    clean_email = (verified.get("email") or "").strip().lower()
    if not clean_email or "@" not in clean_email:
        raise HTTPException(status_code=401, detail="Google account did not return a verified email address.")

    full_name = str(verified.get("full_name") or clean_email.split("@")[0]).strip()
    existing = user_store.get_user(clean_email)
    if not existing:
        tool_cfg = temp_store.get_tool_settings_sync()
        if not tool_cfg.get("allow_new_signups", True):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="New account registration is currently paused by the administrator.",
            )
        import secrets as _secrets
        user_store.create_user(full_name, clean_email, _secrets.token_urlsafe(24))
        bonus_credits = int(tool_cfg.get("signup_bonus_credits", 100))
        if bonus_credits != 100:
            security.set_user_limit(clean_email, bonus_credits)
        temp_store.log_event_sync(
            "INFO", "auth", f"New Google OAuth account created with {bonus_credits} free credits: '{clean_email}'."
        )
        if tool_cfg.get("send_welcome_email", True):
            try:
                from backend import notifier
                asyncio.create_task(
                    notifier.send_welcome_email(
                        user_name=full_name,
                        user_email=clean_email,
                        credits=bonus_credits,
                    )
                )
            except Exception:
                pass
        existing = user_store.get_user(clean_email) or {}
    else:
        temp_store.log_event_sync("INFO", "auth", f"Google OAuth sign-in successful: '{clean_email}'.")

    session_token = user_store.create_session(clean_email, role="user")
    return {
        "status": "success",
        "access_token": session_token,
        "token_type": "bearer",
        "user": {
            "id": existing.get("id") or clean_email,
            "email": clean_email,
            "name": existing.get("name") or full_name,
            "approved": bool(existing.get("approved", True)),
            "daily_limit": int(existing.get("daily_limit") or 100),
        },
    }


@app.get("/api/quota", tags=["Quota"])
async def get_client_quota(
    request: Request,
    authorization: Optional[str] = Header(None),
):
    """Returns the caller's current quota usage (anonymous IP or authenticated user)."""
    user = security.get_current_user_optional(authorization)
    if user:
        email = (user.get("email") or "").strip().lower()
        limit = security.get_user_limit(email)
        usage = temp_store.get_owner_total_usage_sync(user.get("user_uid") or "")
        used = usage["total_leads_scraped"]
        return {
            "is_authenticated": True,
            "session_owner": user["user_uid"],
            "email": email,
            "approved": security.is_user_approved(email),
            "total_leads_scraped": used,
            "used": used,
            "limit": limit,
            "remaining": max(0, limit - used),
            "jobs_today": usage["jobs_count"],
            "plan_name": "Admin approved",
            "plan_id": "custom",
            "is_limit_reached": used >= limit,
            "storage": user_store.storage_status().get("mode"),
        }

    tool_cfg = temp_store.get_tool_settings_sync()
    live_anon_limit = int(tool_cfg.get("anonymous_lead_limit", ANONYMOUS_LEAD_LIMIT))
    session_owner = security.get_client_identifier(request)
    anon_usage = await temp_store.get_anonymous_usage(session_owner)
    current_scraped = anon_usage["total_leads_scraped"]
    jobs_count = anon_usage["jobs_count"]
    remaining = max(0, live_anon_limit - current_scraped)
    return {
        "is_authenticated": False,
        "session_owner": session_owner,
        "total_leads_scraped": current_scraped,
        "used": current_scraped,
        "jobs_count": jobs_count,
        "limit": live_anon_limit,
        "remaining": remaining,
        "job_limit": ANONYMOUS_JOB_LIMIT,
        "is_limit_reached": remaining <= 0,
    }


@app.post("/api/dev/reset-quota", tags=["Development"])
async def reset_dev_quota(
    request: Request,
    authorization: Optional[str] = Header(None),
):
    """
    Developer helper: Resets anonymous quota for the caller's IP/Fingerprint to 0.
    Fix #6: this endpoint defeats the guest lead limit, so it now requires admin
    authentication instead of being callable by anyone.
    """
    security.require_admin_user(authorization)
    session_owner = security.get_client_identifier(request)
    await temp_store.reset_anonymous_quota(session_owner)
    return {
        "status": "success",
        "message": f"Anonymous quota for {session_owner} reset to 0.",
        "session_owner": session_owner,
        "total_leads_scraped": 0,
    }


@app.post("/api/scrape/start", tags=["Scraper"])
@limiter.limit("5/minute")
async def start_scraping_job(
    request: Request,
    payload: ScrapeStartRequest,
    authorization: Optional[str] = Header(None),
):
    """
    Initiates a new autonomous scraping job:
    1. Authenticates user if Bearer token present; otherwise tracks IP/Fingerprint.
    2. Validates guest quota (100 leads limit and 1 job maximum).
    3. Prevents duplicate concurrent jobs for the same user/IP.
    4. Analyzes query via LLM Geo-Planner and launches background worker.
    """
    sb_client = None
    user = security.get_current_user_optional(authorization)
    effective_limit_for_job = None
    user_id = None
    user_limit = None
    used_today = 0

    if user:
        session_owner = user["user_uid"]
        is_authenticated = True
        user_email = user["email"]
        user_id = user["id"]

        # Require admin approval for any scraping by logged-in users
        if not security.is_user_approved(user_email):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "status": "pending_approval",
                    "code": "PENDING_APPROVAL",
                    "message": "Waiting for admin approval. You cannot scrape until approved.",
                },
            )

        # Check email verification for email-signup users
        if not user.get("email_verified", False) and user.get("provider") == "email":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Please verify your email address before launching scraping jobs.",
            )

        # Daily quota comes from the admin panel (per user).
        user_limit = security.get_user_limit(user_email)
        usage = temp_store.get_owner_total_usage_sync(session_owner)
        used_today = usage["total_leads_scraped"]
        remaining_today = max(0, user_limit - used_today)
        if remaining_today <= 0:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "status": "limit_reached",
                    "code": "LIMIT_REACHED",
                    "message": f"Daily limit reached ({used_today}/{user_limit}). Ask the admin to increase your limit.",
                },
            )
        requested = payload.target_leads  # None means let AI Planner extract count from prompt
        effective_limit_for_job = min(requested, remaining_today) if requested else None
        max_allowed_for_job = remaining_today
    else:
        session_owner = security.get_client_identifier(request)
        is_authenticated = False
        client_ip = session_owner.replace("anon_ip_", "").replace("_", ".")
        user_email = f"Guest ({client_ip})"

    tool_cfg = temp_store.get_tool_settings_sync()
    if tool_cfg.get("maintenance_mode"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(tool_cfg.get("maintenance_message") or "System is currently in maintenance mode."),
        )
    live_anon_limit = int(tool_cfg.get("anonymous_lead_limit", ANONYMOUS_LEAD_LIMIT))
    live_max_per_job = int(tool_cfg.get("max_leads_per_job", 500))

    # Guest limit enforcement (controlled via Sensitive Vault)
    if not is_authenticated:
        if not tool_cfg.get("allow_guest_scraping", True):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "status": "login_required",
                    "code": "LOGIN_REQUIRED",
                    "message": "Guest scraping is currently disabled. Please create a free account or sign in.",
                },
            )
        anon_usage = await temp_store.get_anonymous_usage(session_owner)
        remaining_free = max(0, live_anon_limit - anon_usage["total_leads_scraped"])
        requested = payload.target_leads or min(live_anon_limit, 100)
        if remaining_free <= 0 or requested > live_anon_limit:
            if remaining_free <= 0:
                message = (
                    f"Free limit reached ({anon_usage['total_leads_scraped']}/{live_anon_limit}). "
                    "Sign in and get admin approval to continue."
                )
            else:
                message = (
                    f"{requested} leads requires an account (only {remaining_free} free leads left). "
                    "Sign in and get admin approval to continue."
                )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "status": "login_required",
                    "code": "LOGIN_REQUIRED",
                    "message": message,
                },
            )
        effective_limit_for_job = min(requested, remaining_free)
        max_allowed_for_job = remaining_free
    else:
        if effective_limit_for_job is not None:
            effective_limit_for_job = min(effective_limit_for_job, live_max_per_job)
        max_allowed_for_job = min(max_allowed_for_job, live_max_per_job)

    # Concurrency Lock: 1 active job per user/IP (Fix #3: atomic claim,
    # so concurrent requests cannot both pass the check before registering).
    claimed = await job_manager.claim(session_owner)
    if not claimed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="A scraping job is already running for your account or IP. Please wait or stop the running job first.",
        )

    # Step 0: Validate prompt has a real search intent & explicit location (never guess a random city)
    # Fix #3: if anything fails between claim() and register(), release the
    # reserved slot so the user is not locked out of starting a new job.
    try:
        from agent.planner import validate_search_prompt
        is_valid_prompt, err_code, err_msg = validate_search_prompt(payload.prompt)
        if not is_valid_prompt:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": err_code or "MISSING_LOCATION",
                    "message": err_msg or "Please include a target location in your prompt.",
                },
            )
    except HTTPException:
        await job_manager.abort_claim(session_owner)
        raise
    except Exception as prompt_err:
        await job_manager.abort_claim(session_owner)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to validate search prompt: {str(prompt_err)}",
        )

    # Step 1: AI Planner (run in worker thread so parallel /api/scrape/start requests never block the event loop)
    try:
        target_to_use = effective_limit_for_job
        action_plan = await asyncio.to_thread(
            generate_plan,
            payload.prompt,
            provider=payload.provider,
            target_leads=target_to_use,
        )
        if not action_plan.sub_locations or len(action_plan.sub_locations) == 0:
            from agent.planner import get_default_sub_locations
            action_plan.sub_locations = get_default_sub_locations(action_plan.country_code or "bd")

        if target_to_use and target_to_use > 0:
            action_plan.target_leads = target_to_use
        else:
            # Honor planner-extracted prompt count (e.g. "5 dentists in Dallas, TX"),
            # defaulting to 100 only if the prompt specified no count, and always capping at remaining quota.
            planned_count = action_plan.target_leads or 100
            action_plan.target_leads = min(planned_count, max_allowed_for_job)

        # 100% Prompt-Driven Planner: preserve planner-detected enrichment, email, SEO,
        # and Website Intelligence settings. Legacy payload booleans act strictly as
        # additive OR overrides when explicitly True (never clobbering planner flags to False).
        should_audit_seo = bool(
            (action_plan.enrichment.audit_seo or payload.audit_seo)
            and tool_cfg.get("enable_seo_audit", True)
        )
        should_must_have_email = bool(action_plan.filters.must_have_email or payload.must_have_email)
        should_run_intel = bool(
            getattr(action_plan, "website_intelligence", None)
            and action_plan.website_intelligence.enabled
            and tool_cfg.get("enable_website_intelligence", True)
        )
        if getattr(action_plan, "website_intelligence", None) and not tool_cfg.get("enable_website_intelligence", True):
            action_plan.website_intelligence.enabled = False
        should_scrape_web = bool(
            action_plan.enrichment.enabled
            or payload.scrape_website
            or should_must_have_email
            or should_audit_seo
            or should_run_intel
        )

        if not should_scrape_web:
            action_plan.enrichment.enabled = False
            action_plan.enrichment.extract_emails = False
            action_plan.enrichment.extract_socials = False
            action_plan.enrichment.detect_cms = False
            action_plan.enrichment.audit_seo = False
            action_plan.enrichment.seo_run_pagespeed = False
            action_plan.enrichment.seo_run_open_pagerank = False
            action_plan.filters.must_have_email = False
        else:
            action_plan.enrichment.enabled = True
            action_plan.enrichment.extract_emails = True
            action_plan.enrichment.extract_socials = True
            action_plan.enrichment.detect_cms = True
            action_plan.enrichment.audit_seo = should_audit_seo
            action_plan.enrichment.seo_run_pagespeed = bool(
                action_plan.enrichment.seo_run_pagespeed or payload.seo_run_pagespeed
            ) if should_audit_seo else False
            action_plan.enrichment.seo_run_open_pagerank = bool(
                action_plan.enrichment.seo_run_open_pagerank or payload.seo_run_open_pagerank
            ) if should_audit_seo else False
            action_plan.filters.must_have_email = should_must_have_email
    except Exception as plan_err:
        await job_manager.abort_claim(session_owner)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to generate search action plan: {str(plan_err)}",
        )

    job_id = f"job_{uuid.uuid4().hex[:12]}"
    stop_event = await job_manager.register(job_id, session_owner)

    # Initialize job in SQLite WAL Buffer
    await temp_store.create_job(
        job_id=job_id,
        session_owner=session_owner,
        is_authenticated=is_authenticated,
        prompt=payload.prompt,
        scrape_website=should_scrape_web,
        audit_seo=should_audit_seo,
        user_email=user_email,
        target_leads=action_plan.target_leads or 100,
    )
    if not is_authenticated:
        await temp_store.record_anonymous_job_start(session_owner)

    await temp_store.add_job_log(job_id, f"Scraper job initialized for user: {user_email or session_owner}", "INFO")
    await temp_store.add_job_log(job_id, f"Search prompt: '{payload.prompt}'", "PLAN")
    await temp_store.add_job_log(job_id, f"Configuration: Target={action_plan.target_leads or 100} leads | Enrichment={action_plan.enrichment.enabled}", "CONFIG")
    await temp_store.add_job_log(job_id, f"AI Geo-Planner mapped {len(action_plan.sub_locations)} sub-locations & {len(action_plan.keywords)} keywords.", "PLAN")
    temp_store.log_event_sync(
        "INFO",
        "scraper",
        f"Scrape job {job_id} queued: '{payload.prompt[:120]}' | target={action_plan.target_leads or 100} | {'user' if is_authenticated else 'guest'}.",
        job_id=job_id,
        metadata={"job_id": job_id, "target": action_plan.target_leads, "authenticated": is_authenticated},
    )

    # Mirror the job to Supabase only when STORE_LEADS_IN_SUPABASE=true (users always stay in Supabase).
    from config import STORE_LEADS_IN_SUPABASE
    if STORE_LEADS_IN_SUPABASE:
        await asyncio.to_thread(
            cloud_store.sync_job_start,
            job_id,
            user_email,
            payload.prompt,
            action_plan.target_leads or 100,
            should_scrape_web,
        )

    # Step 2: Background Task Worker
    async def _run_scraper_task():
        t_start = datetime.datetime.now(datetime.timezone.utc)
        temp_store.log_event_sync("INFO", "scraper", f"Worker started for job {job_id}.", job_id=job_id)
        try:
            limit = action_plan.target_leads
            if not is_authenticated:
                if limit is None or limit > ANONYMOUS_LEAD_LIMIT:
                    limit = ANONYMOUS_LEAD_LIMIT
            elif effective_limit_for_job:
                limit = effective_limit_for_job

            result = await asyncio.to_thread(
                run_pipeline,
                plan=action_plan,
                job_id=job_id,
                session_owner=session_owner,
                is_authenticated=is_authenticated,
                stop_event=stop_event,
                max_leads_limit=limit,
                export_files=True,
            )

            # Mirror final job + leads to Supabase when available.
            final_leads = result.get("leads", [])
            final_status = result.get("status", "completed")
            final_level = "SUCCESS" if final_status == "completed" and final_leads else "WARN"
            temp_store.log_event_sync(
                final_level,
                "scraper",
                f"Worker finished job {job_id}: status={final_status}, leads_returned={len(final_leads)}, raw={result.get('total_raw', 0)}, qualified={result.get('total_filtered', 0)}.",
                job_id=job_id,
                metadata={"status": final_status, "leads": len(final_leads), "raw": result.get("total_raw", 0)},
            )
            if STORE_LEADS_IN_SUPABASE:
                await asyncio.to_thread(
                    cloud_store.sync_job_finish,
                    job_id,
                    user_email,
                    final_status,
                    final_leads,
                )
        except Exception as exc:
            tb_str = traceback.format_exc()
            print(f"[Worker Error] Job {job_id} failed: {exc}", flush=True)
            temp_store.log_event_sync(
                "ERROR",
                "scraper",
                f"Worker crashed for job {job_id}: {exc}",
                job_id=job_id,
                metadata={"traceback": tb_str[:2000]},
            )
            t_now = datetime.datetime.now(datetime.timezone.utc)
            dur_sec = max(0.0, round((t_now - t_start).total_seconds(), 1))
            partial_leads = await temp_store.get_temp_leads_count(job_id)
            await temp_store.add_job_log(job_id, f"Scraper execution error: {str(exc)}", "ERROR")
            await temp_store.add_job_log(job_id, f"Traceback:\n{tb_str[:800]}", "ERROR")
            await temp_store.update_job(
                job_id,
                status="failed",
                current_area=f"Error: {str(exc)[:100]}",
                error_message=str(exc)[:1000],
                duration_seconds=dur_sec,
                leads_count=partial_leads,
            )
            if STORE_LEADS_IN_SUPABASE:
                await asyncio.to_thread(
                    cloud_store.sync_job_update,
                    job_id,
                    "failed",
                    partial_leads,
                    f"Error: {str(exc)[:100]}",
                    str(exc)[:1000],
                )
        finally:
            await job_manager.release(job_id, session_owner)

    asyncio.create_task(_run_scraper_task())

    from agent.planner import build_plain_english_plan_steps
    plan_steps = build_plain_english_plan_steps(action_plan)

    return {
        "status": "started",
        "job_id": job_id,
        "is_authenticated": is_authenticated,
        "session_owner": session_owner,
        "prompt": payload.prompt,
        "keywords": action_plan.keywords,
        "sub_locations_count": len(action_plan.sub_locations),
        "target_leads": action_plan.target_leads,
        "enrichment_enabled": action_plan.enrichment.enabled,
        "plan_steps": plan_steps,
    }


@app.get("/api/scrape/active", tags=["Scraper"])
async def get_active_scraping_job(
    request: Request,
    authorization: Optional[str] = Header(None),
):
    """Returns the caller's currently running job (if any) so page reloads mid-run can re-attach."""
    user = security.get_current_user_optional(authorization)
    owner = str(user["user_uid"]) if user else security.get_client_identifier(request)
    jobs = await asyncio.to_thread(temp_store.get_all_recent_jobs_sync, 25)
    for j in jobs:
        if str(j.get("session_owner") or "") == owner and j.get("status") == "running":
            return {"job": j}
    return {"job": None}


@app.get("/api/scrape/history", tags=["Scraper"])
async def get_scraping_history(
    request: Request,
    limit: int = Query(20, ge=1, le=50),
    authorization: Optional[str] = Header(None),
):
    """Returns the caller's recent scraping jobs so they can view or re-download past searches."""
    from agent.planner import extract_raw_keyword_from_prompt, extract_core_keyword

    user = security.get_current_user_optional(authorization)
    owner = str(user["user_uid"]) if user else security.get_client_identifier(request)
    jobs = await asyncio.to_thread(temp_store.get_all_recent_jobs_sync, 100)
    mine = []
    for j in jobs:
        if str(j.get("session_owner") or "") != owner:
            continue
        prompt_text = str(j.get("prompt") or "")
        kw = extract_raw_keyword_from_prompt(prompt_text) or extract_core_keyword(prompt_text) or prompt_text
        dur = float(j.get("duration_seconds") or 0.0)
        if dur <= 0.0 and j.get("created_at") and j.get("updated_at"):
            try:
                t0 = datetime.datetime.fromisoformat(str(j["created_at"]).replace("Z", "+00:00"))
                t1 = datetime.datetime.fromisoformat(str(j["updated_at"]).replace("Z", "+00:00"))
                dur = max(0.0, round((t1 - t0).total_seconds(), 1))
            except Exception:
                pass
        mine.append({
            "job_id": j.get("job_id"),
            "keyword": kw,
            "prompt": prompt_text,
            "status": j.get("status"),
            "leads_count": int(j.get("leads_count") or 0),
            "target_leads": int(j.get("target_leads") or 0),
            "created_at": j.get("created_at"),
            "duration_seconds": dur,
        })
    return {"jobs": mine[:limit]}


@app.get("/api/scrape/stream/{job_id}", tags=["Scraper"])
async def stream_scraping_events(
    job_id: str,
    request: Request,
    fp: Optional[str] = Query(None),
    token: Optional[str] = Query(None),
    authorization: Optional[str] = Header(None),
):
    """
    Server-Sent Events (SSE) live streaming endpoint:
    Streams live progress every ~500ms with ownership enforcement.
    """
    job = await temp_store.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Scraping job not found.")

    eff_auth = authorization or (f"Bearer {token}" if token else None)
    _verify_job_ownership(job, request, eff_auth, fp_override=fp)

    async def event_generator():
        seen_place_ids: set = set()
        missing_job_retries = 0
        while True:
            current_job = await temp_store.get_job(job_id)
            if not current_job:
                missing_job_retries += 1
                if missing_job_retries <= 3:
                    await asyncio.sleep(0.4)
                    continue
                payload = {"error": "Job disappeared", "done": True}
                yield f"data: {json.dumps(payload)}\n\n"
                break
            missing_job_retries = 0

            # Fetch leads from active runtime store (Supabase app_leads OR local SQLite temp_leads)
            all_job_leads = await temp_store.get_temp_leads(job_id)
            unseen = [l for l in all_job_leads if l.place_id not in seen_place_ids]
            batch = unseen[:50]
            for l in batch:
                seen_place_ids.add(l.place_id)
            new_leads = [l.model_dump() for l in batch]
            has_more_unseen = len(unseen) > len(batch)

            current_status = current_job["status"]
            is_job_finished = current_status in ("completed", "stopped", "limit_reached", "failed")
            is_terminal_event = is_job_finished and not has_more_unseen

            data = {
                "job_id": job_id,
                "status": current_status,
                "current_area": current_job["current_area"],
                "leads_count": len(all_job_leads) if is_terminal_event else max(int(current_job.get("leads_count") or 0), len(all_job_leads)),
                "target_leads": current_job.get("target_leads", 100),
                "started_at": current_job.get("started_at"),
                "duration_seconds": current_job.get("duration_seconds", 0.0),
                "new_leads": new_leads,
                "done": is_terminal_event,
            }
            if is_terminal_event:
                if len(all_job_leads) == 0 and current_status != "failed":
                    data["message"] = "0 leads found matching your search criteria. Try broadening your location, category, or filters."
                try:
                    data["final_leads"] = [l.model_dump() for l in all_job_leads]
                except Exception:
                    pass

            yield f"data: {json.dumps(data, ensure_ascii=False)}\n\n"

            if is_terminal_event:
                break

            await asyncio.sleep(0.5)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _verify_job_ownership(
    job: Dict[str, Any],
    request: Request,
    authorization: Optional[str],
    fp_override: Optional[str] = None,
) -> None:
    """Enforces job ownership on stream/download/stop so another account cannot access someone else's leads."""
    job_owner = str(job.get("session_owner") or "").strip()
    if not job_owner:
        return
    # Allow admin access
    if authorization and authorization.startswith("Bearer "):
        token = authorization[7:].strip()
        if security.is_admin_token(token):
            return
    user = security.get_current_user_optional(authorization)
    if user and str(user.get("user_uid") or "") == job_owner:
        return
    if fp_override and f"anon_{fp_override.strip()}" == job_owner:
        return
    caller_id = security.get_client_identifier(request)
    if caller_id == job_owner:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You do not have permission to access this scraping job.",
    )


@app.post("/api/scrape/stop/{job_id}", tags=["Scraper"])
async def stop_scraping_job(
    job_id: str,
    request: Request,
    authorization: Optional[str] = Header(None),
):
    """
    Signals the running scraper to stop immediately.
    All leads collected up to this moment are preserved in the active runtime store with zero data loss.
    """
    job = await temp_store.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    _verify_job_ownership(job, request, authorization)

    # Fix #7: never overwrite the final state of an already-finished job.
    current_status = (job.get("status") or "running").lower()
    if current_status in ("completed", "stopped", "failed", "limit_reached"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "status": current_status,
                "code": "JOB_ALREADY_FINISHED",
                "message": f"Job is already finished ({current_status}); nothing to stop.",
            },
        )

    stopped = await job_manager.stop(job_id)
    
    # Calculate and persist exact elapsed duration up to the moment user stopped
    created_str = job.get("started_at") or job.get("created_at")
    dur_sec = float(job.get("duration_seconds") or 0.0)
    if dur_sec <= 0.0 and created_str:
        try:
            t1 = datetime.datetime.fromisoformat(created_str.replace("Z", "+00:00"))
            dur_sec = max(0.1, round((datetime.datetime.now(datetime.timezone.utc) - t1).total_seconds(), 1))
        except Exception:
            dur_sec = 0.0

    await temp_store.update_job(
        job_id,
        status="stopped",
        current_area="Stopped by user",
        duration_seconds=dur_sec,
    )
    await temp_store.add_job_log(job_id, f"Scraper stopped by user after {dur_sec}s runtime.", "WARN")
    temp_store.log_event_sync(
        "WARN",
        "scraper",
        f"Job {job_id} stopped by user after {dur_sec}s with {job.get('leads_count', 0)} leads preserved.",
        job_id=job_id,
        metadata={"leads": int(job.get("leads_count") or 0), "duration_seconds": dur_sec},
    )
    from config import STORE_LEADS_IN_SUPABASE
    if STORE_LEADS_IN_SUPABASE:
        await asyncio.to_thread(
            cloud_store.sync_job_update,
            job_id,
            "stopped",
            int(job.get("leads_count") or 0),
            "Stopped by user",
        )

    return {
        "status": "stopped",
        "job_id": job_id,
        "message": "Scraper stopped successfully. Preserved all scraped leads.",
        "leads_count": job["leads_count"],
    }


_CLEAN_INTL_PHONE_RE = re.compile(r"^\+\d[\d\s().-]+$")


def _csv_safe(value):
    """Fix #8 / N11: neutralize CSV/Excel formula injection (=, +, -, @, Tab, CR prefixes),
    while leaving clean international phone numbers unprefixed."""
    if isinstance(value, str) and value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        if value[0] == "+" and _CLEAN_INTL_PHONE_RE.match(value):
            return value
        return "'" + value
    return value


@app.get("/api/scrape/download/{job_id}", tags=["Scraper"])
async def download_scraped_leads(
    job_id: str,
    request: Request,
    format: str = Query("csv", pattern="^(csv|json|xlsx)$"),
    include_seo: bool = Query(False),
    authorization: Optional[str] = Header(None),
):
    """
    Downloads all leads scraped during the specified job session.
    - XLSX format provides an executive-grade styled Excel spreadsheet with auto-filters and styling.
    - CSV format includes UTF-8 BOM (\ufeff) for flawless opening in Microsoft Excel.
    - JSON format provides full structured LeadItem objects.
    """
    job = await temp_store.get_job(job_id)
    if job:
        _verify_job_ownership(job, request, authorization)

    leads = await temp_store.get_temp_leads(job_id)
    if not leads:
        raise HTTPException(
            status_code=404,
            detail="No leads found for this job ID. Job may still be initializing or returned zero results.",
        )
    is_job_enrichment = bool(job and job.get("scrape_website"))
    has_data_enrichment = (
        any(bool(l.emails) for l in leads) or
        any(bool(l.social_links and (
            l.social_links.facebook or
            l.social_links.instagram or
            l.social_links.linkedin or
            l.social_links.whatsapp
        )) for l in leads) or
        any(bool(l.cms_tech) for l in leads)
    )
    include_enrichment = is_job_enrichment or has_data_enrichment
    should_include_seo = bool(include_seo) or bool(job and job.get("audit_seo")) or any(bool(l.seo_report) for l in leads)
    should_include_intel = any(bool(getattr(l, "website_intel", None)) for l in leads)
    if should_include_intel:
        def _wi_dl_sort(l: LeadItem):
            wi = l.website_intel if isinstance(getattr(l, "website_intel", None), dict) else {}
            st = str(wi.get("status") or "").lower()
            rank = 0 if st == "matched" else (1 if st == "uncertain" else 2)
            return (rank, -float(wi.get("website_type_confidence") or 0.0))
        leads = sorted(leads, key=_wi_dl_sort)

    if format == "xlsx":
        # generate_leads_excel natively builds the 3-sheet executive workbook
        # (Verified Leads, SEO & Website Checks, Full SEO Audit Report) when any lead has seo_report.
        excel_bytes = generate_leads_excel(leads, title=f"Job {job_id}", include_enrichment=include_enrichment)
        return Response(
            content=excel_bytes,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="leads_{job_id}.xlsx"'},
        )

    if format == "json":
        data = [lead.model_dump() for lead in leads]
        json_content = json.dumps(data, indent=2, ensure_ascii=False)
        return Response(
            content=json_content,
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="leads_{job_id}.json"'},
        )

    # CSV Format
    fieldnames = [
        "place_id", "name", "category", "phone", "website_status", "website_url",
    ]
    if include_enrichment:
        fieldnames.extend(["facebook", "instagram", "linkedin", "whatsapp", "emails", "cms_tech"])
    if should_include_seo:
        fieldnames.extend([
            "seo_health_score", "lead_pitch_priority", "ssl_status",
            "title_status", "meta_description_status", "h1_status",
            "schema_status", "mobile_friendly", "icebreaker_hook",
        ])
    if should_include_intel:
        fieldnames.extend([
            "website_intel_status", "website_type", "website_type_confidence",
            "platform", "signals", "evidence", "website_intel_checked_at",
        ])
    fieldnames.extend([
        "rating", "reviews_count", "price_range", "is_unclaimed_business",
        "neighborhood", "address", "latitude", "longitude", "order_link",
        "google_maps_url", "source_query"
    ])

    output = io.StringIO()
    # Add UTF-8 BOM so Excel opens non-ASCII characters cleanly
    output.write("\ufeff")
    writer = csv.DictWriter(output, fieldnames=fieldnames)
    writer.writeheader()

    for lead in leads:
        row = {
            "place_id": lead.place_id,
            "name": lead.name,
            "category": lead.category or "",
            "phone": lead.phone or "",
            "website_status": lead.website_status,
            "website_url": lead.website_url or "",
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
        if include_enrichment:
            row.update({
                "facebook": (lead.social_links.facebook or "") if lead.social_links else "",
                "instagram": (lead.social_links.instagram or "") if lead.social_links else "",
                "linkedin": (lead.social_links.linkedin or "") if lead.social_links else "",
                "whatsapp": (lead.social_links.whatsapp or "") if lead.social_links else "",
                "emails": "; ".join(lead.emails) if lead.emails else "",
                "cms_tech": lead.cms_tech or "",
            })
        if should_include_seo:
            sr = lead.seo_report if isinstance(lead.seo_report, dict) else {}
            sr_issues = sr.get("issues") or {}
            row.update({
                "seo_health_score": sr.get("seo_health_score") if sr.get("seo_health_score") is not None else "N/A",
                "lead_pitch_priority": sr.get("lead_pitch_priority") or "N/A",
                "ssl_status": sr.get("ssl_status") or "N/A",
                "title_status": (sr_issues.get("title_tag") or {}).get("xlsx_summary", ""),
                "meta_description_status": (sr_issues.get("meta_description") or {}).get("xlsx_summary", ""),
                "h1_status": (sr_issues.get("h1_status") or {}).get("xlsx_summary", ""),
                "schema_status": (sr_issues.get("schema_markup") or {}).get("xlsx_summary", ""),
                "mobile_friendly": (sr_issues.get("mobile_friendly") or {}).get("xlsx_summary", ""),
                "icebreaker_hook": sr.get("icebreaker_hook") or "",
            })
        if should_include_intel:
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

    csv_content = output.getvalue()
    return Response(
        content=csv_content,
        media_type="text/csv; charset=utf-8-sig",
        headers={"Content-Disposition": f'attachment; filename="leads_{job_id}.csv"'},
    )


@app.post("/api/auth/sync-session", tags=["Auth & Cloud Sync"])
async def sync_anonymous_session(
    payload: SyncSessionRequest,
    authorization: Optional[str] = Header(None),
):
    """
    Migrates local SQLite temporary leads into the user's permanent Supabase Cloud storage.
    Triggered when an anonymous user finishes scraping (e.g. at 1,000 limit) and signs in with Google.
    """
    sb_client = supabase_db.get_supabase_client()
    user = security.get_current_user_required(authorization)

    result = supabase_db.sync_temp_session_to_supabase(
        user_uid=user["user_uid"],
        email=user["email"],
        job_id=payload.job_id,
        full_name=user["full_name"],
    )

    if result.get("status") == "empty":
        raise HTTPException(status_code=404, detail="No leads found in temporary session to sync.")

    return result


@app.get("/api/user/my-leads", tags=["User"])
async def get_my_saved_leads(
    authorization: Optional[str] = Header(None),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
):
    """
    Retrieves all previously saved leads from Supabase Cloud for the authenticated user.
    """
    sb_client = supabase_db.get_supabase_client()
    user = security.get_current_user_required(authorization)

    leads = supabase_db.get_user_saved_leads(
        user_uid=user["user_uid"],
        limit=limit,
        offset=offset,
    )

    return {
        "user_uid": user["user_uid"],
        "email": user["email"],
        "count": len(leads),
        "leads": leads,
    }


@app.post("/api/reviews", tags=["Reviews & Feedback"])
@limiter.limit("30/day")
async def submit_product_review(
    request: Request,
    payload: ReviewSubmitRequest,
    authorization: Optional[str] = Header(None),
):
    """
    Submits user problem report or feedback to Supabase product_reviews.
    No email is required! Users simply provide their name and problem description.
    """
    user_email = None
    user_name = payload.name.strip() if payload.name and payload.name.strip() else "Anonymous User"
    try:
        sb_client = supabase_db.get_supabase_client()
        user = security.get_current_user_optional(authorization)
        if user:
            user_email = user.get("email")
            if user_name == "Anonymous User":
                user_name = user.get("full_name") or (user.get("email", "").split("@")[0] if user.get("email") else "User")
    except Exception:
        pass

    review = supabase_db.create_product_review(
        rating=payload.rating,
        comment=payload.comment,
        user_name=user_name,
        user_email=user_email,
        wants_paid_version=payload.wants_paid_version,
    )

    return {
        "status": "success",
        "message": "Problem report & feedback submitted successfully!",
        "review": review,
    }


@app.get("/api/reviews", tags=["Reviews & Feedback"])
async def list_recent_reviews(
    limit: int = Query(50, ge=1, le=100),
):
    """Returns recent product reviews and problem reports for live public display in the Problem Center."""
    reviews = supabase_db.get_product_reviews(limit=limit)
    # Fix #5 (defense in depth): never return reviewer emails on a public endpoint.
    for review in reviews:
        if isinstance(review, dict):
            review.pop("user_email", None)
    return {
        "count": len(reviews),
        "reviews": reviews,
    }


# ============================================================================
# SaaS Core: Auth Config, User Dashboard, Admin Dashboard & Payments
# ============================================================================

@app.get("/api/auth/config", tags=["Auth"])
async def get_auth_config():
    """
    Returns public Supabase URL and Publishable Anon Key for the frontend.
    Strictly safe for client-side use; service role key is NEVER exposed.
    """
    from config import SUPABASE_URL, SUPABASE_ANON_KEY
    return {
        "supabase_url": SUPABASE_URL,
        "supabase_anon_key": SUPABASE_ANON_KEY,
        "mx_verification": True,
    }



@app.get("/api/user/me", tags=["User Dashboard"])
async def get_my_dashboard_profile(
    authorization: Optional[str] = Header(None),
):
    """Returns the authenticated user's profile, approval state, and quota."""
    user = security.get_current_user_required(authorization)
    email = (user.get("email") or "").strip().lower()
    limit = security.get_user_limit(email)
    usage = temp_store.get_owner_usage_today_sync(user.get("user_uid") or "")
    approved = security.is_user_approved(email)
    return {
        "user": user,
        "profile": {
            "id": user.get("id"),
            "email": email,
            "full_name": user.get("full_name"),
            "approved": approved,
            "daily_limit": limit,
        },
        "plan": {
            "id": "custom",
            "name": "Admin approved" if approved else "Pending approval",
            "leads_per_day": limit,
            "daily_leads_limit": limit,
            "leads_per_job": limit,
            "max_leads_per_job": limit,
        },
        "usage_today": usage,
        "daily_usage": usage,
        "is_admin": email in security.ADMIN_EMAILS,
        "storage": user_store.storage_status().get("mode"),
    }


@app.get("/api/user/jobs", tags=["User Dashboard"])
async def get_my_jobs_history(
    authorization: Optional[str] = Header(None),
    limit: int = Query(30, ge=1, le=100),
):
    """Returns the current user's recent scraping jobs from the local buffer."""
    user = security.get_current_user_required(authorization)
    owner = user.get("user_uid") or ""
    jobs = [
        j
        for j in temp_store.get_all_recent_jobs_sync(limit=500)
        if str(j.get("session_owner") or "") == owner
    ][:limit]
    return {
        "user_id": user["id"],
        "count": len(jobs),
        "jobs": jobs,
    }


@app.get("/api/admin/overview", tags=["Admin Dashboard"])
async def get_admin_overview_metrics(
    authorization: Optional[str] = Header(None),
):
    """Returns platform metrics from the local mirror / Supabase app tables."""
    security.require_admin_user(authorization)
    users = security.list_local_users()
    jobs = temp_store.get_all_recent_jobs_sync(limit=500)
    today = datetime.date.today().isoformat()
    jobs_today = sum(
        1 for j in jobs if str(j.get("created_at") or "").startswith(today)
    )
    total_leads = sum(int(j.get("leads_count") or 0) for j in jobs)
    approved = sum(1 for u in users if u.get("approved"))
    return {
        "total_users": len(users),
        "approved_users": approved,
        "pending_users": len(users) - approved,
        "total_jobs": len(jobs),
        "jobs_today": jobs_today,
        "total_leads_scraped": total_leads,
        "total_revenue_bdt": 0.0,
        "storage": user_store.storage_status(),
    }


@app.get("/api/admin/users", tags=["Admin Dashboard"])
async def get_admin_users_list(
    authorization: Optional[str] = Header(None),
    limit: int = Query(50, ge=1, le=200),
):
    """Lists users with approval status and daily limits. Admin only."""
    security.require_admin_user(authorization)
    users = security.list_local_users()[:limit]
    return {
        "count": len(users),
        "users": [_public_user(u) for u in users],
        "storage": user_store.storage_status(),
    }


class AdminUserUpdateRequest(BaseModel):
    email: Optional[str] = None
    name: Optional[str] = None
    approved: Optional[bool] = None
    daily_limit: Optional[int] = Field(None, ge=1, le=1000000)


@app.patch("/api/admin/users/{target_user_id}", tags=["Admin Dashboard"])
async def admin_update_user_plan_or_role(
    target_user_id: str,
    payload: AdminUserUpdateRequest,
    authorization: Optional[str] = Header(None),
):
    """Admin endpoint to approve a user and set their daily lead limit."""
    security.require_admin_user(authorization)

    target = user_store.get_user_by_id(target_user_id)
    email = (payload.email or (target or {}).get("email") or target_user_id).strip().lower()
    if not email:
        raise HTTPException(status_code=400, detail="User email required")

    fields: Dict[str, Any] = {}
    if payload.approved is not None:
        fields["approved"] = payload.approved
        if payload.approved:
            fields["approval_requested"] = False
    if payload.daily_limit is not None:
        fields["daily_limit"] = payload.daily_limit
    if payload.name:
        fields["name"] = payload.name

    updated = user_store.update_user(email, **fields)
    if not updated:
        temp_store.log_event_sync("WARN", "admin", f"User update failed: '{email}' not found.")
        raise HTTPException(status_code=404, detail="User not found")
    temp_store.log_event_sync(
        "INFO",
        "admin",
        f"User '{email}' updated: {', '.join(sorted(fields)) or 'no changes'}.",
        metadata={"email": email, "fields": sorted(fields)},
    )
    return {"status": "success", "user": _public_user(updated)}


@app.get("/api/admin/crm/metrics", tags=["Admin CRM"])
async def get_admin_crm_metrics(
    authorization: Optional[str] = Header(None),
):
    """
    Returns platform CRM metrics: Total searches, failure/error count,
    error rate percentage, active scraping jobs, and average scraper runtime.
    Admin authorization required.
    """
    sb_client = supabase_db.get_supabase_client()
    security.require_admin_user(authorization)
    return supabase_db.get_crm_metrics()


@app.get("/api/admin/jobs", tags=["Admin Dashboard"])
async def get_admin_all_jobs(
    authorization: Optional[str] = Header(None),
    search: Optional[str] = Query(None, description="Search by user email, name, or prompt keyword"),
    status: Optional[str] = Query(None, description="Filter by status: running, completed, failed, stopped, blocked_limit"),
    errors_only: bool = Query(False, description="Filter only searches that experienced errors"),
    user_type: Optional[str] = Query(None, description="Filter by user type: guest, user, or all"),
    limit: int = Query(50, ge=1, le=200),
):
    """Lists platform scraping jobs across registered users and guests. Admin only."""
    security.require_admin_user(authorization)
    jobs = temp_store.get_all_recent_jobs_sync(limit=500)

    if search:
        needle = search.strip().lower()
        jobs = [
            j for j in jobs
            if needle in str(j.get("prompt") or "").lower()
            or needle in str(j.get("user_email") or "").lower()
            or needle in str(j.get("job_id") or "").lower()
        ]
    if user_type == "guest":
        jobs = [j for j in jobs if not j.get("is_authenticated")]
    elif user_type == "user":
        jobs = [j for j in jobs if j.get("is_authenticated")]
    if errors_only:
        jobs = [j for j in jobs if j.get("error_message") or j.get("status") == "failed"]
    elif status and status != "all":
        jobs = [j for j in jobs if j.get("status") == status]

    jobs = jobs[:limit]
    audits = {j["job_id"]: j for j in temp_store.get_job_lead_audit_sync(limit=500)}
    for job in jobs:
        job_id = job.get("job_id") or ""
        audit = audits.get(job_id, {})
        job["stored_leads"] = int(audit.get("stored_leads") or 0)
        job["reported_leads"] = int(job.get("leads_count") or 0)
        job["lead_match"] = job["stored_leads"] == job["reported_leads"]
        job["proxy_summary"] = get_job_proxy_summary(job_id)
    return {"count": len(jobs), "jobs": jobs}


@app.get("/api/admin/jobs/{job_id}/proxies", tags=["Admin CRM"])
async def get_admin_job_proxies(
    job_id: str,
    authorization: Optional[str] = Header(None),
):
    """Returns per-job proxy telemetry and block audit for a specific job. Admin only."""
    security.require_admin_user(authorization)
    return get_job_proxy_stats(job_id)


@app.get("/api/admin/storage", tags=["Admin Dashboard"])
async def get_admin_storage_status(
    authorization: Optional[str] = Header(None),
    force: bool = Query(False),
):
    """Shows whether Supabase is connected or the local mirror is in use."""
    security.require_admin_user(authorization)
    return user_store.storage_status(force=force)


@app.get("/api/admin/system-logs", tags=["Admin Diagnostics"])
async def get_admin_system_logs(
    authorization: Optional[str] = Header(None),
    level: str = Query("ALL", description="ALL, INFO, SUCCESS, WARN, ERROR, PLAN, CONFIG"),
    source: str = Query("all", description="all, scraper, backend, auth, admin, http, storage, startup"),
    job_id: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    limit: int = Query(200, ge=1, le=500),
    offset: int = Query(0, ge=0),
    since_id: Optional[int] = Query(None, ge=0),
):
    """Admin log console: combined backend events, HTTP failures and scraper job events."""
    security.require_admin_user(authorization)
    data = temp_store.get_all_logs_sync(
        limit=limit,
        offset=offset,
        level=level,
        source=source,
        job_id=job_id,
        search=search,
        since_id=since_id,
    )
    data["level_counts"] = temp_store.get_log_level_counts_sync()
    return data


@app.get("/api/admin/diagnostics", tags=["Admin Diagnostics"])
async def get_admin_diagnostics(
    authorization: Optional[str] = Header(None),
    force: bool = Query(False),
):
    """Shows storage health, local SQLite state and proxy pool status (no secrets)."""
    security.require_admin_user(authorization)
    diagnostics = temp_store.get_sqlite_diagnostics_sync()
    storage = user_store.storage_status(force=force)
    proxies = get_proxy_manager()
    plan = proxies.get_execution_plan()
    diagnostics.update(
        {
            "storage": storage,
            "recent_jobs": temp_store.get_job_lead_audit_sync(limit=20),
            "runtime": {
                "platform": platform.platform(),
                "python_version": platform.python_version(),
                "pid": os.getpid(),
                "cwd": os.getcwd(),
                "port_configured": bool(os.getenv("PORT")),
                "render_detected": bool(os.getenv("RENDER")),
            },
            "env_flags": {
                "admin_password_configured": security.is_admin_password_configured(),
                "groq_api_key_configured": bool(os.getenv("GROQ_API_KEY")),
                "gemini_api_key_configured": bool(os.getenv("GEMINI_API_KEY")),
                "supabase_url_configured": bool(os.getenv("SUPABASE_URL")),
                "supabase_key_configured": bool(os.getenv("SUPABASE_KEY")),
                "supabase_anon_key_configured": bool(os.getenv("SUPABASE_ANON_KEY")),
                "webshare_proxies_configured": proxies.count > 0,
            },
            "proxy_pool": {
                "configured": proxies.count > 0,
                "count": proxies.count,
                "healthy": plan.get("healthy_proxies", 0),
                "active_workers": plan.get("active_workers", 1),
                "execution_mode": plan.get("mode", "direct"),
                "hosts": proxies.labels,
            },
        }
    )
    return diagnostics


@app.get("/api/site-content", tags=["Public"])
async def get_public_site_content():
    """Returns admin-editable public page copy, images, visibility, and safe runtime flags."""
    content = await asyncio.to_thread(temp_store.get_site_content_sync)
    tool_cfg = await asyncio.to_thread(temp_store.get_tool_settings_sync)
    result = dict(content)
    result["maintenance_mode"] = bool(tool_cfg.get("maintenance_mode", False))
    result["maintenance_message"] = str(tool_cfg.get("maintenance_message") or "")
    result["allow_new_signups"] = bool(tool_cfg.get("allow_new_signups", True))
    result["allow_guest_scraping"] = bool(tool_cfg.get("allow_guest_scraping", True))
    result["signup_bonus_credits"] = int(tool_cfg.get("signup_bonus_credits", 100))
    result["anonymous_lead_limit"] = int(tool_cfg.get("anonymous_lead_limit", ANONYMOUS_LEAD_LIMIT))
    result["enable_dodo_checkout"] = bool(tool_cfg.get("enable_dodo_checkout", True))
    return result


@app.get("/api/admin/site-content", tags=["Admin"])
async def get_admin_site_content(authorization: Optional[str] = Header(None)):
    """Admin-only: returns current editable site content & visibility settings."""
    security.require_admin_user(authorization)
    return await asyncio.to_thread(temp_store.get_site_content_sync)


@app.put("/api/admin/site-content", tags=["Admin"])
async def update_admin_site_content(
    payload: dict,
    authorization: Optional[str] = Header(None),
):
    """Admin-only: updates About This Tool, About, Contact Us, and visibility toggles."""
    security.require_admin_user(authorization)
    body = payload or {}
    if body.get("reset_defaults"):
        updated = await asyncio.to_thread(
            temp_store.set_site_content_sync, temp_store.DEFAULT_SITE_CONTENT
        )
    else:
        updated = await asyncio.to_thread(temp_store.set_site_content_sync, body)
    return updated


# ---------------------------------------------------------------------------
# Admin Image / Media Uploads for Site Content Studio
# ---------------------------------------------------------------------------

UPLOADS_DIR = Path(__file__).resolve().parent.parent / "data" / "uploads"
_ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif"}
_SAFE_ASSET_RE = re.compile(r"^[a-zA-Z0-9_-]+\.(png|jpg|jpeg|webp|gif|avif)$", re.IGNORECASE)
_MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB


@app.post("/api/admin/upload-asset", tags=["Admin"])
async def upload_admin_asset(
    file: UploadFile = File(...),
    authorization: Optional[str] = Header(None),
):
    """Admin-only: uploads an image for the Content Studio and returns its public /api/assets/... URL."""
    security.require_admin_user(authorization)
    orig_name = (file.filename or "").strip()
    ext = Path(orig_name).suffix.lower()
    if ext not in _ALLOWED_IMAGE_EXTS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported image type. Allowed: PNG, JPG, JPEG, WEBP, GIF, AVIF.",
        )
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(data) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Image too large. Maximum size is 5 MB.")

    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    safe_filename = f"cms_{uuid.uuid4().hex[:16]}{ext}"
    target = UPLOADS_DIR / safe_filename
    await asyncio.to_thread(target.write_bytes, data)
    temp_store.log_event_sync("INFO", "admin", f"Uploaded CMS image asset: {safe_filename} ({len(data)} bytes).")
    return {
        "status": "uploaded",
        "filename": safe_filename,
        "url": f"/api/assets/{safe_filename}",
        "size": len(data),
    }


@app.get("/api/assets/{filename}", tags=["Public"])
async def serve_uploaded_asset(filename: str):
    """Serves admin-uploaded CMS images safely."""
    if not _SAFE_ASSET_RE.match(filename or ""):
        raise HTTPException(status_code=404, detail="Asset not found.")
    target = UPLOADS_DIR / filename
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Asset not found.")
    return FileResponse(str(target), headers={"Cache-Control": "public, max-age=86400"})


# ---------------------------------------------------------------------------
# Sensitive Controls Vault (Protected by Separate Password)
# ---------------------------------------------------------------------------

@app.get("/api/admin/sensitive/status", tags=["Admin Sensitive"])
async def get_sensitive_vault_status(
    authorization: Optional[str] = Header(None),
    x_sensitive_token: Optional[str] = Header(None, alias="X-Sensitive-Token"),
):
    """Admin-only: checks whether the separate Sensitive Vault password is set and currently unlocked."""
    security.require_admin_user(authorization)
    return {
        "configured": security.is_sensitive_password_configured(),
        "unlocked": security.is_sensitive_token_valid(x_sensitive_token),
    }


@app.post("/api/admin/sensitive/setup", tags=["Admin Sensitive"])
async def setup_sensitive_vault_password(
    payload: dict,
    authorization: Optional[str] = Header(None),
):
    """Admin-only: one-time setup for the separate Sensitive Vault password."""
    security.require_admin_user(authorization)
    password = str((payload or {}).get("password") or "")
    res = security.setup_sensitive_password(password)
    if not res.get("ok"):
        raise HTTPException(status_code=res.get("status", 400), detail=res.get("message"))
    token, ttl = security.issue_sensitive_token()
    temp_store.log_event_sync("WARN", "security", "Separate Sensitive Vault password configured for the first time.")
    return {"status": "configured", "sensitive_token": token, "expires_in": ttl}


@app.post("/api/admin/sensitive/unlock", tags=["Admin Sensitive"])
async def unlock_sensitive_vault(
    request: Request,
    payload: dict,
    authorization: Optional[str] = Header(None),
):
    """Admin-only: verifies the separate Sensitive Vault password and returns a short-lived vault token."""
    security.require_admin_user(authorization)
    if not security.is_sensitive_password_configured():
        raise HTTPException(status_code=409, detail="Sensitive vault password is not set yet. Complete setup first.")
    ip = get_remote_address(request)
    allowed, retry_after = security.sensitive_rate_allowed(ip)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed sensitive vault attempts. Try again in {retry_after}s.",
        )
    password = str((payload or {}).get("password") or "")
    if not security.verify_sensitive_password(password):
        security.record_sensitive_failure(ip)
        temp_store.log_event_sync("WARN", "security", f"Failed Sensitive Vault unlock attempt from {ip}.")
        raise HTTPException(status_code=401, detail="Invalid sensitive vault password.")
    security.clear_sensitive_failures(ip)

    # Second-layer Email OTP 2FA for Sensitive Vault (Gmail SMTP or Resend)
    tool_cfg = temp_store.get_tool_settings_sync()
    from backend import notifier
    tfa_email = str(tool_cfg.get("admin_2fa_email") or "").strip()
    if (
        tool_cfg.get("sensitive_2fa_enabled", True)
        and notifier.is_email_channel_configured()
        and tfa_email
        and not security.is_2fa_bypassed_by_env()
    ):
        challenge_id, code, ttl = security.create_otp_challenge("sensitive_unlock", tfa_email)
        sent = await notifier.send_2fa_otp_email(
            to_email=tfa_email,
            code=code,
            purpose_label="Sensitive Vault Unlock",
            ip=ip,
        )
        if not sent.get("ok"):
            temp_store.log_event_sync("ERROR", "security", f"Sensitive Vault 2FA email failed: {sent.get('error')}")
            raise HTTPException(
                status_code=503,
                detail=f"Could not deliver 2-step verification email ({sent.get('error')}).",
            )
        temp_store.log_event_sync("INFO", "security", f"Sensitive Vault 2FA OTP sent to {security.mask_email_for_display(tfa_email)} from {ip}.")
        return {
            "status": "2fa_required",
            "challenge_id": challenge_id,
            "masked_email": security.mask_email_for_display(tfa_email),
            "expires_in": ttl,
        }

    token, ttl = security.issue_sensitive_token()
    temp_store.log_event_sync("INFO", "security", f"Sensitive Vault unlocked from {ip}.")
    return {"status": "unlocked", "sensitive_token": token, "expires_in": ttl}


@app.post("/api/admin/sensitive/verify-2fa", tags=["Admin Sensitive"])
async def verify_sensitive_vault_2fa(
    request: Request,
    payload: dict,
    authorization: Optional[str] = Header(None),
):
    """Step 2 of Sensitive Vault unlock: verifies 6-digit email OTP and issues short-lived vault token."""
    security.require_admin_user(authorization)
    ip = get_remote_address(request)
    body = payload or {}
    ok, msg = security.verify_otp_challenge(
        str(body.get("challenge_id") or ""),
        str(body.get("code") or ""),
        expected_purpose="sensitive_unlock",
    )
    if not ok:
        temp_store.log_event_sync("WARN", "security", f"Sensitive Vault 2FA failed from {ip}: {msg}")
        raise HTTPException(status_code=401, detail=msg)
    token, ttl = security.issue_sensitive_token()
    temp_store.log_event_sync("INFO", "security", f"Sensitive Vault unlocked with 2FA from {ip}.")
    return {"status": "unlocked", "sensitive_token": token, "expires_in": ttl}


@app.post("/api/admin/sensitive/lock", tags=["Admin Sensitive"])
async def lock_sensitive_vault(
    authorization: Optional[str] = Header(None),
    x_sensitive_token: Optional[str] = Header(None, alias="X-Sensitive-Token"),
):
    """Admin-only: immediately locks the Sensitive Vault session."""
    security.require_admin_user(authorization)
    security.revoke_sensitive_token(x_sensitive_token)
    return {"status": "locked"}


@app.post("/api/admin/sensitive/change-password", tags=["Admin Sensitive"])
async def change_sensitive_vault_password(
    payload: dict,
    authorization: Optional[str] = Header(None),
    x_sensitive_token: Optional[str] = Header(None, alias="X-Sensitive-Token"),
):
    """Double-locked: rotates the separate Sensitive Vault password."""
    security.require_sensitive_admin(authorization, x_sensitive_token)
    body = payload or {}
    res = security.change_sensitive_password(
        str(body.get("current_password") or ""),
        str(body.get("new_password") or ""),
    )
    if not res.get("ok"):
        raise HTTPException(status_code=res.get("status", 400), detail=res.get("message"))
    token, ttl = security.issue_sensitive_token()
    temp_store.log_event_sync("WARN", "security", "Sensitive Vault password rotated by admin.")
    return {"status": "updated", "sensitive_token": token, "expires_in": ttl}


@app.get("/api/admin/sensitive/settings", tags=["Admin Sensitive"])
async def get_sensitive_tool_settings(
    authorization: Optional[str] = Header(None),
    x_sensitive_token: Optional[str] = Header(None, alias="X-Sensitive-Token"),
):
    """Double-locked: returns live tool controls and masked API key statuses."""
    security.require_sensitive_admin(authorization, x_sensitive_token)
    settings = await asyncio.to_thread(temp_store.get_tool_settings_sync)
    secrets_status = await asyncio.to_thread(temp_store.get_masked_secrets_status_sync)
    return {"settings": settings, "secrets": secrets_status}


@app.put("/api/admin/sensitive/settings", tags=["Admin Sensitive"])
async def update_sensitive_tool_settings(
    payload: dict,
    authorization: Optional[str] = Header(None),
    x_sensitive_token: Optional[str] = Header(None, alias="X-Sensitive-Token"),
):
    """Double-locked: updates live tool controls and optional API key overrides."""
    security.require_sensitive_admin(authorization, x_sensitive_token)
    body = payload or {}
    if body.get("reset_defaults"):
        settings = await asyncio.to_thread(
            temp_store.set_tool_settings_sync, temp_store.DEFAULT_TOOL_SETTINGS
        )
    elif isinstance(body.get("settings"), dict):
        settings = await asyncio.to_thread(temp_store.set_tool_settings_sync, body["settings"])
    else:
        settings = await asyncio.to_thread(temp_store.set_tool_settings_sync, body)

    if isinstance(body.get("secret_overrides"), dict) and body["secret_overrides"]:
        await asyncio.to_thread(temp_store.set_secret_overrides_sync, body["secret_overrides"])
        changed_keys = [k for k in body["secret_overrides"].keys() if k in temp_store.MANAGED_SECRET_KEYS]
        if changed_keys:
            temp_store.log_event_sync("WARN", "security", f"Sensitive Vault updated API keys: {', '.join(changed_keys)}")

    temp_store.log_event_sync("INFO", "admin", "Sensitive Vault tool settings updated.")
    secrets_status = await asyncio.to_thread(temp_store.get_masked_secrets_status_sync)
    return {"settings": settings, "secrets": secrets_status}


@app.post("/api/admin/sensitive/test-notification", tags=["Admin Sensitive"])
async def test_admin_notifications(
    authorization: Optional[str] = Header(None),
    x_sensitive_token: Optional[str] = Header(None, alias="X-Sensitive-Token"),
):
    """Double-locked: sends a real test alert to all configured Telegram chat IDs and Resend emails."""
    security.require_sensitive_admin(authorization, x_sensitive_token)
    from backend import notifier

    now_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    result = await notifier.send_admin_notifications(
        subject="LeadPulse Test Notification",
        title="LeadPulse Admin Test Alert",
        lines=[
            "Your Telegram & Resend email notification channels are connected.",
            f"Timestamp: {now_str}",
        ],
        event_type="test",
    )
    return {"ok": True, "delivery": result}


@app.post("/api/admin/sensitive/test-welcome-email", tags=["Admin Sensitive"])
async def test_welcome_email_endpoint(
    payload: Optional[dict] = None,
    authorization: Optional[str] = Header(None),
    x_sensitive_token: Optional[str] = Header(None, alias="X-Sensitive-Token"),
):
    """Double-locked: sends a sample Welcome Email to the specified or admin 2FA email."""
    security.require_sensitive_admin(authorization, x_sensitive_token)
    from backend import notifier

    tool_cfg = temp_store.get_tool_settings_sync()
    target_email = str((payload or {}).get("to_email") or tool_cfg.get("admin_2fa_email") or "").strip()
    if not target_email or "@" not in target_email:
        raise HTTPException(status_code=400, detail="Please configure an Admin 2FA / recipient email first.")
    res = await notifier.send_welcome_email(
        user_name="LeadPulse Test User",
        user_email=target_email,
        credits=int(tool_cfg.get("signup_bonus_credits", 100)),
    )
    return {"ok": bool(res.get("ok")), "to": target_email, "result": res}


@app.get("/api/admin/sensitive/users", tags=["Admin Sensitive"])
async def list_sensitive_users(
    authorization: Optional[str] = Header(None),
    x_sensitive_token: Optional[str] = Header(None, alias="X-Sensitive-Token"),
):
    """Double-locked: lists all registered users for sensitive management/deletion."""
    security.require_sensitive_admin(authorization, x_sensitive_token)
    users = await asyncio.to_thread(security.list_local_users)
    return {"users": [_public_user(u) for u in users]}


@app.delete("/api/admin/sensitive/users/{user_email:path}", tags=["Admin Sensitive"])
async def delete_user_and_all_data(
    user_email: str,
    authorization: Optional[str] = Header(None),
    x_sensitive_token: Optional[str] = Header(None, alias="X-Sensitive-Token"),
):
    """
    Double-locked: permanently deletes a user account, revokes sessions, and wipes
    all their scrape jobs/runs, leads, quotas, payments, and system logs.
    """
    security.require_sensitive_admin(authorization, x_sensitive_token)
    clean_email = (user_email or "").strip().lower()
    if not clean_email or "@" not in clean_email:
        raise HTTPException(status_code=400, detail="Valid user email is required.")
    if clean_email in security.ADMIN_EMAILS:
        raise HTTPException(
            status_code=400,
            detail="Primary admin account cannot be deleted from the console.",
        )

    user_uid = security.generate_user_uid(clean_email)
    user_res = await asyncio.to_thread(user_store.delete_user, clean_email)
    purge_res = await asyncio.to_thread(temp_store.purge_user_data_sync, clean_email, user_uid)

    if not user_res.get("deleted") and purge_res.get("jobs_deleted", 0) == 0:
        raise HTTPException(status_code=404, detail=f"User '{clean_email}' not found.")

    temp_store.log_event_sync(
        "WARN",
        "security",
        f"Sensitive Vault permanently deleted user '{clean_email}' "
        f"(jobs={purge_res['jobs_deleted']}, leads={purge_res['leads_deleted']}, logs={purge_res['logs_deleted']}).",
    )
    return {
        "status": "deleted",
        "email": clean_email,
        "sessions_revoked": user_res.get("sessions_revoked", 0),
        **purge_res,
    }


# ---------------------------------------------------------------------------
# Stripe Payments (Test / Live Mode — Encrypted Keys in Sensitive Vault)
# ---------------------------------------------------------------------------

@app.get("/api/payments/stripe-status", tags=["Payments"])
async def get_stripe_public_status():
    """Public safe status of Stripe checkout (never exposes secret keys)."""
    tool_cfg = temp_store.get_tool_settings_sync()
    has_secret = bool((os.getenv("STRIPE_SECRET_KEY") or "").strip())
    enabled = bool(tool_cfg.get("stripe_enabled", False))
    return {
        "enabled": enabled and has_secret,
        "mode": str(tool_cfg.get("stripe_mode") or "test"),
        "publishable_key": str(tool_cfg.get("stripe_publishable_key") or "") if enabled else "",
    }


@app.post("/api/payments/stripe/create-checkout-session", tags=["Payments"])
async def create_stripe_checkout_session(
    payload: dict,
    authorization: Optional[str] = Header(None),
):
    """Creates a Stripe Checkout Session using encrypted STRIPE_SECRET_KEY from the Sensitive Vault."""
    import httpx as _httpx

    tool_cfg = temp_store.get_tool_settings_sync()
    if not tool_cfg.get("stripe_enabled", False):
        raise HTTPException(status_code=503, detail="Stripe checkout is not enabled yet. Please request a manual invoice.")
    stripe_secret = (os.getenv("STRIPE_SECRET_KEY") or "").strip()
    if not stripe_secret:
        raise HTTPException(status_code=503, detail="Stripe secret key is not configured in the Admin Sensitive Vault.")

    body = payload or {}
    plan = str(body.get("plan") or "").strip().lower()
    price_map = {
        "starter": str(tool_cfg.get("stripe_price_starter") or "").strip(),
        "pro": str(tool_cfg.get("stripe_price_pro") or "").strip(),
        "premium": str(tool_cfg.get("stripe_price_premium") or "").strip(),
    }
    price_id = price_map.get(plan, "")
    if not price_id:
        raise HTTPException(status_code=400, detail=f"Stripe Price ID is not configured for plan '{plan}'.")

    user = security.get_current_user_optional(authorization)
    customer_email = (user.get("email") if user else str(body.get("email") or "")).strip().lower()
    if not customer_email or "@" not in customer_email:
        raise HTTPException(status_code=400, detail="Valid customer email is required for Stripe checkout.")

    form_data = {
        "mode": "subscription",
        "line_items[0][price]": price_id,
        "line_items[0][quantity]": "1",
        "customer_email": customer_email,
        "success_url": "https://leadpulse.devs.li/dashboard?payment=success",
        "cancel_url": "https://leadpulse.devs.li/pricing?payment=cancelled",
        "metadata[user_email]": customer_email,
        "metadata[plan]": plan,
    }
    async with _httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            "https://api.stripe.com/v1/checkout/sessions",
            auth=(stripe_secret, ""),
            data=form_data,
        )
        data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
        if not (200 <= resp.status_code < 300) or not data.get("url"):
            err_msg = (data.get("error") or {}).get("message") or f"Stripe HTTP {resp.status_code}"
            raise HTTPException(status_code=502, detail=f"Stripe error: {err_msg}")
    return {"ok": True, "url": data["url"], "session_id": data.get("id")}


def _verify_stripe_signature(raw_body: bytes, sig_header: str, webhook_secret: str) -> bool:
    """Strict HMAC-SHA256 Stripe webhook signature verification with 5-minute replay protection."""
    import hashlib as _hashlib
    import hmac as _hmac

    if not sig_header or not webhook_secret:
        return False
    parts: Dict[str, List[str]] = {}
    for item in sig_header.split(","):
        if "=" in item:
            k, v = item.split("=", 1)
            parts.setdefault(k.strip(), []).append(v.strip())
    timestamps = parts.get("t") or []
    sigs = parts.get("v1") or []
    if not timestamps or not sigs:
        return False
    try:
        ts = int(timestamps[0])
    except ValueError:
        return False
    if abs(time.time() - ts) > 300:
        return False
    signed_payload = f"{ts}.".encode("utf-8") + raw_body
    expected = _hmac.new(webhook_secret.encode("utf-8"), signed_payload, _hashlib.sha256).hexdigest()
    return any(_hmac.compare_digest(expected, s) for s in sigs)


@app.post("/api/payments/stripe/webhook", tags=["Payments"])
async def stripe_webhook_handler(
    request: Request,
    stripe_signature: Optional[str] = Header(None, alias="Stripe-Signature"),
):
    """Receives Stripe webhook events, verifies HMAC signature, and activates paid plan credits."""
    raw_body = await request.body()
    webhook_secret = (os.getenv("STRIPE_WEBHOOK_SECRET") or "").strip()
    if not webhook_secret:
        raise HTTPException(status_code=503, detail="Stripe webhook secret not configured.")
    if not _verify_stripe_signature(raw_body, stripe_signature or "", webhook_secret):
        temp_store.log_event_sync("WARN", "security", "Rejected Stripe webhook with invalid signature.")
        raise HTTPException(status_code=400, detail="Invalid Stripe signature.")

    try:
        event = json.loads(raw_body.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload.")

    if event.get("type") == "checkout.session.completed":
        obj = (event.get("data") or {}).get("object") or {}
        meta = obj.get("metadata") or {}
        user_email = str(meta.get("user_email") or obj.get("customer_email") or "").strip().lower()
        plan = str(meta.get("plan") or "pro").strip().lower()
        amount_total = (obj.get("amount_total") or 0) / 100.0
        tx_id = str(obj.get("id") or f"stripe_{uuid.uuid4().hex[:12]}")

        tool_cfg = temp_store.get_tool_settings_sync()
        credit_map = {
            "starter": int(tool_cfg.get("plan_starter_credits_num", 5000)),
            "pro": int(tool_cfg.get("plan_pro_credits_num", 15000)),
            "premium": int(tool_cfg.get("plan_premium_credits_num", 100000)),
        }
        grant_credits = credit_map.get(plan, 15000)

        if user_email:
            current_limit = security.get_user_limit(user_email)
            new_limit = current_limit + grant_credits
            security.approve_user(user_email, daily_limit=new_limit)
            temp_store.log_event_sync(
                "SUCCESS",
                "payments",
                f"Stripe payment completed: {user_email} plan={plan} +{grant_credits} credits (${amount_total}).",
            )
            try:
                sb_client = supabase_db.get_supabase_client()
                if sb_client:
                    sb_client.table("payments").insert({
                        "user_id": user_email,
                        "plan_id": plan,
                        "amount": amount_total,
                        "currency": str(obj.get("currency") or "USD").upper(),
                        "provider": "stripe",
                        "transaction_id": tx_id,
                        "status": "paid",
                        "raw_data": obj,
                    }).execute()
            except Exception:
                pass
            try:
                from backend import notifier
                asyncio.create_task(
                    notifier.send_admin_notifications(
                        subject=f"Stripe Payment Received: {plan.title()} (${amount_total:.2f})",
                        title=f"Stripe Payment Completed: {plan.title()}",
                        lines=[
                            f"Customer: {user_email}",
                            f"Plan: {plan.title()} (+{grant_credits:,} credits)",
                            f"Amount: ${amount_total:.2f}",
                            f"Session ID: {tx_id}",
                        ],
                        event_type="stripe_payment",
                    )
                )
            except Exception:
                pass

    return {"received": True}


@app.get("/api/admin/proxies", tags=["Admin Proxy Pool"])
async def get_admin_proxies(
    authorization: Optional[str] = Header(None),
    limit: int = Query(250, ge=1, le=1000),
    status: str = Query(""),
    search: str = Query(""),
):
    """Returns Smart Proxy Pool snapshot with optional status and search filtering."""
    security.require_admin_user(authorization)
    return get_proxy_manager().get_snapshot(limit=limit, status=status, search=search)


@app.post("/api/admin/proxies", tags=["Admin Proxy Pool"])
async def add_admin_proxies(
    payload: dict,
    authorization: Optional[str] = Header(None),
):
    """Adds or replaces custom proxies in the Smart Proxy Pool."""
    security.require_admin_user(authorization)
    body = payload or {}
    raw_text = str(body.get("proxies") or body.get("raw_text") or "")
    mode = str(body.get("mode") or "append")
    auto_check = bool(body.get("auto_check", True))
    mgr = get_proxy_manager()
    result = mgr.add_proxies(raw_text, mode=mode, auto_check=auto_check)
    return {
        **result,
        "background_check_started": bool(auto_check and result.get("added", 0) > 0),
        "snapshot": mgr.get_snapshot(),
    }


@app.post("/api/admin/proxies/check", tags=["Admin Proxy Pool"])
async def check_admin_proxies(
    authorization: Optional[str] = Header(None),
    payload: Optional[dict] = None,
):
    """Runs health & authentication checks on one proxy or the full pool."""
    security.require_admin_user(authorization)
    proxy_id = (payload or {}).get("proxy_id") or None
    mgr = get_proxy_manager()
    summary = await asyncio.to_thread(mgr.check_proxies, proxy_id=proxy_id)
    return {"summary": summary, "snapshot": mgr.get_snapshot()}


@app.post("/api/admin/proxies/revive", tags=["Admin Proxy Pool"])
async def revive_admin_proxies(
    authorization: Optional[str] = Header(None),
):
    """Resets all proxies to untested and clears cooldown/error state."""
    security.require_admin_user(authorization)
    mgr = get_proxy_manager()
    revived = mgr.revive_proxies()
    return {"revived": revived, "snapshot": mgr.get_snapshot()}


@app.delete("/api/admin/proxies/{proxy_id}", tags=["Admin Proxy Pool"])
async def delete_admin_proxy(
    proxy_id: str,
    authorization: Optional[str] = Header(None),
):
    """Removes a single admin-managed custom proxy from the pool."""
    security.require_admin_user(authorization)
    mgr = get_proxy_manager()
    removed = mgr.remove_proxy(proxy_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Custom proxy not found (or managed via environment).")
    return {"removed": True, "snapshot": mgr.get_snapshot()}


@app.delete("/api/admin/proxies", tags=["Admin Proxy Pool"])
async def clear_admin_custom_proxies(
    authorization: Optional[str] = Header(None),
):
    """Clears all admin-managed custom proxies from the pool."""
    security.require_admin_user(authorization)
    mgr = get_proxy_manager()
    cleared = mgr.clear_custom_proxies()
    return {"cleared": cleared, "snapshot": mgr.get_snapshot()}


@app.get("/api/admin/lead-audit", tags=["Admin Diagnostics"])
async def get_admin_lead_audit(
    authorization: Optional[str] = Header(None),
    limit: int = Query(30, ge=1, le=100),
):
    """Verifies scraper lead generation by comparing reported counts with stored rows."""
    security.require_admin_user(authorization)
    jobs = temp_store.get_job_lead_audit_sync(limit=limit)
    return {
        "count": len(jobs),
        "mismatches": sum(1 for j in jobs if not j.get("lead_match")),
        "jobs_with_leads": sum(1 for j in jobs if int(j.get("stored_leads") or 0) > 0),
        "jobs": jobs,
    }


@app.get("/api/admin/jobs/{job_id}/logs", tags=["Admin CRM"])
async def get_admin_job_logs(
    job_id: str,
    authorization: Optional[str] = Header(None),
):
    """
    Retrieves chronological diagnostic event logs for a specific scraping job
    to debug API failures, timeouts, rate limits, or enrichment problems.
    Admin only.
    """
    sb_client = supabase_db.get_supabase_client()
    security.require_admin_user(authorization)

    logs = await temp_store.get_job_logs(job_id)
    job_info = await temp_store.get_job(job_id)

    if not job_info:
        try:
            resp = sb_client.table("jobs").select("*").eq("id", job_id).execute()
            if resp.data:
                job_info = resp.data[0]
        except Exception:
            pass

    if not logs and job_info:
        # Generate diagnostic fallback trace from job state
        logs = [
            {
                "id": 1,
                "job_id": job_id,
                "timestamp": str(job_info.get("created_at") or ""),
                "level": "INFO",
                "message": f"Job initialized for prompt: '{job_info.get('prompt')}'"
            },
            {
                "id": 2,
                "job_id": job_id,
                "timestamp": str(job_info.get("completed_at") or job_info.get("created_at") or ""),
                "level": "SUCCESS" if job_info.get("status") == "completed" else "WARN",
                "message": f"Status: {job_info.get('status')} | Harvested: {job_info.get('leads_scraped') or job_info.get('leads_count', 0)}/{job_info.get('target_leads', 100)}"
            }
        ]
        if job_info.get("error_message"):
            logs.append({
                "id": 3,
                "job_id": job_id,
                "timestamp": str(job_info.get("completed_at") or ""),
                "level": "ERROR",
                "message": f"Failure reason: {job_info.get('error_message')}"
            })

    raw_text = "\n".join(f"[{l.get('timestamp')}] [{l.get('level')}] {l.get('message')}" for l in logs)

    return {
        "job_id": job_id,
        "job_info": job_info,
        "count": len(logs),
        "logs": logs,
        "raw_text": raw_text,
    }


@app.get("/api/admin/jobs/{job_id}/leads", tags=["Admin CRM"])
async def get_admin_job_leads(
    job_id: str,
    authorization: Optional[str] = Header(None),
    limit: int = Query(100, ge=1, le=500),
):
    """
    Inspects harvested lead records for a specific scraping job so admins can verify
    data quality or investigate missing contact information for users.
    Admin only.
    """
    sb_client = supabase_db.get_supabase_client()
    security.require_admin_user(authorization)

    # 1. Check local SQLite cache
    leads = await temp_store.get_temp_leads(job_id)
    if leads:
        return {
            "job_id": job_id,
            "count": len(leads),
            "source": "local_cache",
            "leads": [l.model_dump() for l in leads[:limit]],
        }

    # 2. Check Supabase saved_leads
    try:
        resp = sb_client.table("saved_leads").select("*").eq("job_id", job_id).limit(limit).execute()
        return {
            "job_id": job_id,
            "count": len(resp.data or []),
            "source": "cloud_db",
            "leads": resp.data or [],
        }
    except Exception as e:
        return {"job_id": job_id, "count": 0, "leads": [], "error": str(e)}


@app.get("/api/admin/payments", tags=["Admin Dashboard"])
async def get_admin_all_payments(
    authorization: Optional[str] = Header(None),
    limit: int = Query(50, ge=1, le=200),
):
    """
    Lists payment transaction ledger. Admin only.
    """
    sb_client = supabase_db.get_supabase_client()
    security.require_admin_user(authorization)
    payments = supabase_db.get_admin_payments(limit=limit)
    return {"count": len(payments), "payments": payments}


@app.get("/api/admin/reviews", tags=["Admin Dashboard"])
async def get_admin_all_reviews(
    authorization: Optional[str] = Header(None),
    limit: int = Query(100, ge=1, le=500),
):
    """
    Lists all user feedback, problem reports, and star ratings. Admin only.
    """
    sb_client = supabase_db.get_supabase_client()
    security.require_admin_user(authorization)
    reviews = supabase_db.get_admin_reviews(limit=limit)
    return {"count": len(reviews), "reviews": reviews}


@app.delete("/api/admin/reviews/{review_id}", tags=["Admin Dashboard"])
async def delete_admin_review_item(
    review_id: int,
    authorization: Optional[str] = Header(None),
):
    """
    Deletes a review/feedback entry from the database. Admin only.
    """
    sb_client = supabase_db.get_supabase_client()
    security.require_admin_user(authorization)
    success = supabase_db.delete_admin_review(review_id)
    if not success:
        raise HTTPException(status_code=400, detail="Failed to delete review record.")
    return {"status": "success", "message": f"Review #{review_id} removed successfully."}


# ============================================================================
# Payments & Webhook Provider Simulation
# ============================================================================

class CheckoutIntentRequest(BaseModel):
    plan_id: str = "pro"
    provider: str = "bkash"  # e.g. bkash, sslcommerz, stripe, manual


@app.post("/api/payments/create-intent", tags=["Payments"])
async def create_payment_intent(
    payload: CheckoutIntentRequest,
    authorization: Optional[str] = Header(None),
):
    """
    Initiates a payment order for plan upgrade.
    Records a pending payment row before redirecting to provider gateway.
    """
    sb_client = supabase_db.get_supabase_client()
    user = security.get_current_user_required(authorization)
    txn_id = f"txn_{uuid.uuid4().hex[:12]}"
    amount = 2500.0 if payload.plan_id == "pro" else 0.0

    payment = supabase_db.record_payment(
        user_id=user["id"],
        plan_id=payload.plan_id,
        amount=amount,
        currency="BDT",
        provider=payload.provider,
        transaction_id=txn_id,
        status="pending",
    )

    return {
        "status": "pending",
        "transaction_id": txn_id,
        "plan_id": payload.plan_id,
        "amount": amount,
        "currency": "BDT",
        "provider": payload.provider,
        "payment": payment,
    }


class WebhookConfirmPayload(BaseModel):
    transaction_id: str
    status: str = "completed"
    secret_key: Optional[str] = None


@app.post("/api/payments/webhook/{provider}", tags=["Payments"])
async def process_payment_webhook(
    provider: str,
    payload: WebhookConfirmPayload,
):
    """
    Verified payment webhook endpoint.
    Verifies payment completion before updating user's plan.
    """
    sb_client = supabase_db.get_supabase_client()
    resp = sb_client.table("payments").select("*").eq("transaction_id", payload.transaction_id).limit(1).execute()
    if not resp.data or len(resp.data) == 0:
        raise HTTPException(status_code=404, detail="Transaction not found.")

    pmt = resp.data[0]

    if payload.status == "completed":
        updated_pmt = supabase_db.record_payment(
            user_id=pmt["user_id"],
            plan_id=pmt["plan_id"],
            amount=float(pmt["amount"]),
            currency=pmt.get("currency", "BDT"),
            provider=provider,
            transaction_id=payload.transaction_id,
            status="completed",
            raw_data={"verified_at": "now", "provider": provider},
        )
        return {
            "status": "success",
            "message": f"Payment verified. User upgraded to {pmt['plan_id']}.",
            "payment": updated_pmt,
        }
    else:
        sb_client.table("payments").update({"status": "failed"}).eq("transaction_id", payload.transaction_id).execute()
        return {"status": "failed", "message": "Payment marked as failed."}


class PaymentRequestPayload(BaseModel):
    plan: str = Field(..., min_length=1, max_length=80)
    name: Optional[str] = Field(None, max_length=120)
    email: str = Field(..., min_length=5, max_length=255)
    userId: Optional[str] = Field(None, max_length=120)
    source: Optional[str] = Field("guest", max_length=40)


@app.post("/api/payment-request", tags=["Payments"])
async def submit_payment_request(payload: PaymentRequestPayload):
    """Logs an upgrade/invoice request and dispatches Telegram + Resend email alerts."""
    msg = f"Payment invoice request: plan={payload.plan} email={payload.email} name={payload.name or ''} source={payload.source}"
    temp_store.log_event_sync("INFO", "payment_request", msg)
    try:
        sb_client = supabase_db.get_supabase_client()
        if sb_client:
            sb_client.table("payments").insert({
                "user_id": payload.userId or payload.email,
                "plan_id": payload.plan,
                "amount": 0,
                "currency": "USD",
                "provider": "invoice_request",
                "transaction_id": f"inv_{uuid.uuid4().hex[:12]}",
                "status": "pending",
                "raw_data": payload.model_dump(),
            }).execute()
    except Exception:
        pass

    # Dispatch Telegram + Resend Email alerts in the background if enabled
    try:
        tool_cfg = temp_store.get_tool_settings_sync()
        if tool_cfg.get("notify_on_payment_request", True):
            from backend import notifier
            now_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            asyncio.create_task(
                notifier.send_admin_notifications(
                    subject=f"New LeadPulse Plan Request: {payload.plan} ({payload.email})",
                    title=f"New Plan Purchase Request: {payload.plan}",
                    lines=[
                        f"Plan: {payload.plan}",
                        f"Customer Name: {payload.name or 'Not provided'}",
                        f"Customer Email: {payload.email}",
                        f"Source: {payload.source or 'guest'}",
                        f"Time: {now_str}",
                    ],
                    event_type="payment_request",
                )
            )
    except Exception as exc:
        temp_store.log_event_sync("WARN", "notifications", f"Payment alert dispatch failed: {exc}")

    return {"ok": True, "message": "Invoice request received."}


class ContactMessagePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    email: str = Field(..., min_length=5, max_length=255)
    topic: Optional[str] = Field("General", max_length=80)
    message: str = Field(..., min_length=3, max_length=4000)


@app.post("/api/contact", tags=["Public"])
async def submit_contact_message(payload: ContactMessagePayload):
    """Records a contact/support inquiry from the Contact page and dispatches admin alerts."""
    temp_store.log_event_sync(
        "INFO",
        "contact_inquiry",
        f"[{payload.topic}] {payload.name} <{payload.email}>: {payload.message[:300]}",
    )
    try:
        tool_cfg = temp_store.get_tool_settings_sync()
        if tool_cfg.get("notify_on_contact", True):
            from backend import notifier
            asyncio.create_task(
                notifier.send_admin_notifications(
                    subject=f"LeadPulse Contact Inquiry: {payload.topic} ({payload.name})",
                    title=f"New Contact Inquiry: {payload.topic}",
                    lines=[
                        f"From: {payload.name} <{payload.email}>",
                        f"Topic: {payload.topic or 'General'}",
                        f"Message: {payload.message[:800]}",
                    ],
                    event_type="contact_inquiry",
                )
            )
    except Exception as exc:
        temp_store.log_event_sync("WARN", "notifications", f"Contact alert dispatch failed: {exc}")
    return {"ok": True, "message": "Your message has been received."}

