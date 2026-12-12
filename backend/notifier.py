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
