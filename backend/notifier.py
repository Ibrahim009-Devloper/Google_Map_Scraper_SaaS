"""
Multi-channel admin notification engine:
- Telegram Bot API (supports multiple chat IDs / accounts simultaneously)
- Resend Email API (supports multiple recipient emails simultaneously)
"""

from __future__ import annotations

import html
import os
import re
from typing import Any, Dict, List

import httpx

from backend import temp_store


def _parse_list(raw: str) -> List[str]:
    if not raw:
        return []
    parts = re.split(r"[\r\n,;]+", str(raw))
    out: List[str] = []
    seen = set()
    for p in parts:
        clean = p.strip()
        if clean and clean not in seen:
            seen.add(clean)
            out.append(clean)
    return out


async def send_admin_notifications(
    *,
    subject: str,
    title: str,
    lines: List[str],
    event_type: str = "general",
) -> Dict[str, Any]:
    """
    Sends notifications to ALL configured Telegram chat IDs and Resend email recipients.
    Returns a detailed delivery report per channel.
    """
    settings = temp_store.get_tool_settings_sync()

    # Telegram config (encrypted vault overrides os.environ automatically)
    tg_token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    tg_chats = _parse_list(settings.get("telegram_chat_ids", ""))
    env_chat = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    if env_chat:
        for cid in _parse_list(env_chat):
            if cid not in tg_chats:
                tg_chats.append(cid)

    # Resend config
    resend_key = (os.getenv("RESEND_API_KEY") or "").strip()
    from_email = (settings.get("notification_from_email") or "").strip() or "LeadPulse <onboarding@resend.dev>"
    to_emails = _parse_list(settings.get("notification_to_emails", ""))

    tg_results: List[Dict[str, Any]] = []
    email_results: List[Dict[str, Any]] = []

    tg_text = f"<b>{html.escape(title)}</b>\n\n" + "\n".join(html.escape(l) for l in lines if l)
    html_rows = "".join(
        f"<p style='margin:6px 0;color:#3F382C;font-size:14px;line-height:1.5'>{html.escape(l)}</p>"
        for l in lines
        if l
    )
    email_html = (
        "<div style='font-family:Inter,Arial,sans-serif;max-width:560px;margin:0 auto;"
        "padding:24px;background:#FDF9F0;border:1px solid #E5DDD0;border-radius:14px;'>"
        f"<h2 style='margin:0 0 14px;color:#241F18;font-size:18px;'>{html.escape(title)}</h2>"
        f"{html_rows}"
        "<hr style='border:none;border-top:1px solid #E5DDD0;margin:18px 0 10px;'/>"
        "<p style='margin:0;color:#8A8070;font-size:11px;'>LeadPulse Admin Alert System</p>"
        "</div>"
    )

    async with httpx.AsyncClient(timeout=12.0) as client:
        # 1. Telegram multi-account fanout
        if tg_token and tg_chats:
            api_url = f"https://api.telegram.org/bot{tg_token}/sendMessage"
            for chat_id in tg_chats:
                try:
                    resp = await client.post(
                        api_url,
                        json={
                            "chat_id": chat_id,
                            "text": tg_text,
                            "parse_mode": "HTML",
                            "disable_web_page_preview": True,
                        },
                    )
                    body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
                    if resp.status_code == 200 and body.get("ok"):
                        tg_results.append({"chat_id": chat_id, "ok": True})
                    else:
                        err = body.get("description") or f"HTTP {resp.status_code}"
                        tg_results.append({"chat_id": chat_id, "ok": False, "error": str(err)})
                except Exception as exc:
                    tg_results.append({"chat_id": chat_id, "ok": False, "error": str(exc)[:140]})

        # 2. Resend email delivery
        if resend_key and to_emails:
            try:
                resp = await client.post(
                    "https://api.resend.com/emails",
                    headers={
                        "Authorization": f"Bearer {resend_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "from": from_email,
                        "to": to_emails,
                        "subject": subject,
                        "html": email_html,
                    },
                )
                body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
                if 200 <= resp.status_code < 300 and body.get("id"):
                    email_results.append({"to": to_emails, "ok": True, "id": body.get("id")})
                else:
                    err = body.get("message") or body.get("error") or f"HTTP {resp.status_code}"
                    email_results.append({"to": to_emails, "ok": False, "error": str(err)})
            except Exception as exc:
                email_results.append({"to": to_emails, "ok": False, "error": str(exc)[:140]})

    tg_ok = sum(1 for r in tg_results if r.get("ok"))
    em_ok = sum(1 for r in email_results if r.get("ok"))
    temp_store.log_event_sync(
        "INFO",
        "notifications",
        f"Alert ({event_type}): telegram={tg_ok}/{len(tg_results)} email={em_ok}/{len(email_results)}",
    )

    return {
        "telegram_configured": bool(tg_token and tg_chats),
        "email_configured": bool(resend_key and to_emails),
        "telegram": tg_results,
        "email": email_results,
    }


async def send_welcome_email(
    *,
    user_name: str,
    user_email: str,
    credits: int = 100,
) -> Dict[str, Any]:
    """
    Sends a professional welcome email to a newly registered user via Resend,
    including their free credit allowance and the admin's reply-to email for upgrades.
    """
    resend_key = (os.getenv("RESEND_API_KEY") or "").strip()
    if not resend_key:
        return {"ok": False, "error": "RESEND_API_KEY not configured"}

    settings = temp_store.get_tool_settings_sync()
    from_email = (settings.get("notification_from_email") or "").strip() or "LeadPulse <onboarding@resend.dev>"
    reply_to = (settings.get("welcome_reply_to_email") or "").strip()
    if not reply_to:
        site_content = temp_store.get_site_content_sync()
        reply_to = str(site_content.get("contact_email") or "").strip()

    safe_name = html.escape((user_name or "").strip() or "there")
    safe_reply = html.escape(reply_to) if reply_to else ""
    upgrade_line = (
        f"Need more leads or ready to upgrade to Starter, Pro, or Premium? "
        f"Simply reply to this email or contact us directly at "
        f"<a href='mailto:{safe_reply}' style='color:#3F382C;font-weight:600;'>{safe_reply}</a> "
        f"and we will activate your plan right away."
        if safe_reply
        else "Need more leads or ready to upgrade to Starter, Pro, or Premium? Simply reply to this email and our team will help you right away."
    )

    email_html = (
        "<div style='font-family:Inter,Arial,sans-serif;max-width:580px;margin:0 auto;"
        "padding:32px;background:#FDF9F0;border:1px solid #E5DDD0;border-radius:16px;color:#3F382C;'>"
        "<div style='margin-bottom:20px;'>"
        "<span style='display:inline-block;background:#3F382C;color:#FDF9F0;padding:6px 14px;"
        "border-radius:999px;font-size:12px;font-weight:600;letter-spacing:0.04em;'>LeadPulse</span>"
        "</div>"
        f"<h1 style='margin:0 0 12px;font-size:22px;color:#241F18;'>Welcome to LeadPulse, {safe_name}!</h1>"
        "<p style='margin:0 0 16px;font-size:14px;line-height:1.6;color:#524A3E;'>"
        "Your workspace is ready. You can now find local businesses on Google Maps, collect public website emails, "
        "run plain-English website checks, and generate branded SEO audit reports in minutes."
        "</p>"
        "<div style='background:#FFFFFF;border:1px solid #E5DDD0;border-radius:12px;padding:16px;margin:18px 0;'>"
        f"<p style='margin:0;font-size:14px;color:#241F18;'><strong>Your free starting balance: {int(credits)} credits</strong> "
        f"({int(credits)} leads · 1 credit = 1 lead)</p>"
        "</div>"
        "<p style='margin:0 0 22px;'>"
        "<a href='https://leadpulse.devs.li/dashboard' style='display:inline-block;background:#3F382C;color:#FDF9F0;"
        "text-decoration:none;padding:12px 24px;border-radius:999px;font-size:14px;font-weight:600;'>"
        "Open Your LeadPulse Workspace &rarr;</a>"
        "</p>"
        "<div style='background:#F7F1E6;border-radius:12px;padding:16px;margin-top:20px;'>"
        "<p style='margin:0 0 6px;font-size:13px;font-weight:600;color:#241F18;'>Looking to upgrade your plan?</p>"
        f"<p style='margin:0;font-size:13px;line-height:1.55;color:#524A3E;'>{upgrade_line}</p>"
        "</div>"
        "<p style='margin:22px 0 0;font-size:11px;color:#8A8070;'>"
        "LeadPulse · https://leadpulse.devs.li</p>"
        "</div>"
    )

    payload: Dict[str, Any] = {
        "from": from_email,
        "to": [user_email],
        "subject": f"Welcome to LeadPulse — Your {int(credits)} free credits are ready",
        "html": email_html,
    }
    if reply_to:
        payload["reply_to"] = reply_to

    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": f"Bearer {resend_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
            if 200 <= resp.status_code < 300 and body.get("id"):
                temp_store.log_event_sync("INFO", "notifications", f"Welcome email sent to {user_email} (id={body.get('id')}).")
                return {"ok": True, "id": body.get("id")}
            err = body.get("message") or body.get("error") or f"HTTP {resp.status_code}"
            temp_store.log_event_sync("WARN", "notifications", f"Welcome email to {user_email} failed: {err}")
            return {"ok": False, "error": str(err)}
    except Exception as exc:
        temp_store.log_event_sync("WARN", "notifications", f"Welcome email error for {user_email}: {exc}")
        return {"ok": False, "error": str(exc)[:140]}


async def send_2fa_otp_email(
    *,
    to_email: str,
    code: str,
    purpose_label: str,
    ip: str = "",
) -> Dict[str, Any]:
    """Sends a 6-digit 2-Step Verification code via Resend."""
    resend_key = (os.getenv("RESEND_API_KEY") or "").strip()
    if not resend_key:
        return {"ok": False, "error": "RESEND_API_KEY not configured"}

    settings = temp_store.get_tool_settings_sync()
    from_email = (settings.get("notification_from_email") or "").strip() or "LeadPulse Security <onboarding@resend.dev>"

    safe_purpose = html.escape(purpose_label)
    safe_code = html.escape(code)
    safe_ip = html.escape(ip or "unknown")
    email_html = (
        "<div style='font-family:Inter,Arial,sans-serif;max-width:480px;margin:0 auto;"
        "padding:28px;background:#FDF9F0;border:1px solid #E5DDD0;border-radius:16px;color:#3F382C;'>"
        f"<p style='margin:0 0 8px;font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.12em;color:#8A8070;'>"
        f"LeadPulse 2-Step Verification</p>"
        f"<h2 style='margin:0 0 12px;font-size:20px;color:#241F18;'>{safe_purpose}</h2>"
        "<p style='margin:0 0 18px;font-size:13px;line-height:1.55;color:#524A3E;'>"
        "Use the 6-digit verification code below to complete your sign-in. This code expires in <strong>5 minutes</strong> "
        "and can only be used once.</p>"
        "<div style='background:#241F18;color:#FDF9F0;text-align:center;padding:18px;border-radius:12px;"
        "font-family:monospace;font-size:32px;font-weight:700;letter-spacing:0.35em;margin:16px 0;'>"
        f"{safe_code}</div>"
        f"<p style='margin:14px 0 0;font-size:11px;color:#8A8070;'>Request IP: {safe_ip}. "
        "If you did not request this code, ignore this email and change your admin password immediately.</p>"
        "</div>"
    )

    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": f"Bearer {resend_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "from": from_email,
                    "to": [to_email],
                    "subject": f"{code} — LeadPulse {purpose_label} Code",
                    "html": email_html,
                },
            )
            body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
            if 200 <= resp.status_code < 300 and body.get("id"):
                return {"ok": True, "id": body.get("id")}
            err = body.get("message") or body.get("error") or f"HTTP {resp.status_code}"
            return {"ok": False, "error": str(err)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:140]}
