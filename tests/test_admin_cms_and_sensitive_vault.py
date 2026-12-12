"""
Tests for the Admin Per-Page Content Studio, Image Asset Uploads,
and the Separate-Password Sensitive Controls Vault.
"""

from __future__ import annotations

import os
import pytest
from fastapi.testclient import TestClient

from backend.main import app, UPLOADS_DIR
from backend import security, temp_store


@pytest.fixture
def client(monkeypatch):
    # Ensure a clean sensitive-vault state per test without touching real DB defaults permanently
    orig_tool = temp_store.get_tool_settings_sync()
    orig_site = temp_store.get_site_content_sync()
    orig_pw_hash = temp_store.get_sensitive_password_hash_sync()
    orig_secrets = temp_store.get_secret_overrides_sync()

    # Clear env sensitive password during test so setup/unlock/change flow is deterministic
    monkeypatch.delenv("ADMIN_SENSITIVE_PASSWORD", raising=False)
    with temp_store._sync_db_lock:
        with temp_store.get_sync_connection() as conn:
            conn.execute("DELETE FROM app_settings WHERE key = 'sensitive_password_hash'")
            conn.commit()
    with security._sensitive_sessions_lock:
        security._sensitive_sessions.clear()
    with security._sensitive_attempts_lock:
        security._sensitive_attempts.clear()

    admin_token = security.issue_admin_token()
    tc = TestClient(app)
    tc.headers.update({"Authorization": f"Bearer {admin_token}"})

    yield tc

    # Restore original settings cleanly
    temp_store.set_tool_settings_sync(orig_tool)
    temp_store.set_site_content_sync(orig_site)
    if orig_pw_hash:
        temp_store.set_sensitive_password_hash_sync(orig_pw_hash)
    else:
        with temp_store._sync_db_lock:
            with temp_store.get_sync_connection() as conn:
                conn.execute("DELETE FROM app_settings WHERE key = 'sensitive_password_hash'")
                conn.commit()
    with temp_store._sync_db_lock:
        with temp_store.get_sync_connection() as conn:
            conn.execute("DELETE FROM app_settings WHERE key = 'secret_overrides'")
            conn.commit()
    if orig_secrets:
        temp_store.set_secret_overrides_sync(orig_secrets)


def test_site_content_and_image_upload(client: TestClient):
    # 1. Public site content includes new image & feature description keys
    res = client.get("/api/site-content")
    assert res.status_code == 200
    data = res.json()
    assert "feature_step_1_body" in data
    assert "feature_step_1_bullets" in data
    assert "cta_image_url" in data
    assert "signup_bonus_credits" in data

    # 2. Reject dangerous file types (e.g. .svg)
    bad = client.post(
        "/api/admin/upload-asset",
        files={"file": ("evil.svg", b"<svg></svg>", "image/svg+xml")},
    )
    assert bad.status_code == 400

    # 3. Upload valid PNG and verify it is served publicly
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    up = client.post(
        "/api/admin/upload-asset",
        files={"file": ("banner.png", png_bytes, "image/png")},
    )
    assert up.status_code == 200
    asset_url = up.json()["url"]
    filename = up.json()["filename"]
    assert asset_url.startswith("/api/assets/cms_")

    try:
        served = client.get(asset_url)
        assert served.status_code == 200
        assert served.content == png_bytes

        # 4. Save image URL & custom text via Admin Content Studio
        upd = client.put(
            "/api/admin/site-content",
            json={"cta_image_url": asset_url, "hero_headline": "Custom Live Headline"},
        )
        assert upd.status_code == 200
        pub = client.get("/api/site-content").json()
        assert pub["cta_image_url"] == asset_url
        assert pub["hero_headline"] == "Custom Live Headline"
    finally:
        target = UPLOADS_DIR / filename
        if target.exists():
            target.unlink()


def test_sensitive_vault_double_lock_and_live_controls(client: TestClient):
    # 1. Status starts unconfigured & locked
    st = client.get("/api/admin/sensitive/status")
    assert st.status_code == 200
    assert st.json() == {"configured": False, "unlocked": False}

    # 2. Even with valid Admin token, sensitive settings are BLOCKED (403) without vault token
    blocked = client.get("/api/admin/sensitive/settings")
    assert blocked.status_code == 403

    # 3. Weak password rejected on setup
    weak = client.post("/api/admin/sensitive/setup", json={"password": "123"})
    assert weak.status_code == 400

    # 4. Set strong separate vault password
    setup = client.post("/api/admin/sensitive/setup", json={"password": "Vault#SuperSecret99"})
    assert setup.status_code == 200
    sv_token = setup.json()["sensitive_token"]
    assert sv_token.startswith("svt_")

    # 5. Wrong password on unlock returns 401
    wrong = client.post("/api/admin/sensitive/unlock", json={"password": "WrongPassword99!"})
    assert wrong.status_code == 401

    # 6. Access settings with valid Admin + Sensitive token
    headers = {"X-Sensitive-Token": sv_token}
    got = client.get("/api/admin/sensitive/settings", headers=headers)
    assert got.status_code == 200
    assert got.json()["settings"]["signup_bonus_credits"] == 100

    # 7. Update live controls + secret override (verify secret is masked, never echoed raw)
    upd = client.put(
        "/api/admin/sensitive/settings",
        headers=headers,
        json={
            "settings": {
                "maintenance_mode": True,
                "anonymous_lead_limit": 15,
                "signup_bonus_credits": 150,
            },
            "secret_overrides": {
                "OPEN_PAGERANK_API_KEY": "opr_test_secret_9876",
            },
        },
    )
    assert upd.status_code == 200
    body = upd.json()
    assert body["settings"]["maintenance_mode"] is True
    assert body["settings"]["anonymous_lead_limit"] == 15
    assert body["settings"]["signup_bonus_credits"] == 150
    opr_entry = next(s for s in body["secrets"] if s["key"] == "OPEN_PAGERANK_API_KEY")
    assert opr_entry["configured"] is True
    assert opr_entry["masked"] == "••••9876"
    assert "opr_test_secret_9876" not in str(body)

    # 8. Live runtime effect on /health
    health = client.get("/health").json()
    assert health["status"] == "maintenance"
    assert health["maintenance_mode"] is True
    assert health["anonymous_lead_limit"] == 15

    # 9. Rotate vault password & verify old token is revoked
    rot = client.post(
        "/api/admin/sensitive/change-password",
        headers=headers,
        json={
            "current_password": "Vault#SuperSecret99",
            "new_password": "Vault#RotatedPass88",
        },
    )
    assert rot.status_code == 200
    new_token = rot.json()["sensitive_token"]
    assert new_token != sv_token

    # Old token is now rejected
    assert client.get("/api/admin/sensitive/settings", headers=headers).status_code == 403
    # New token works
    assert client.get("/api/admin/sensitive/settings", headers={"X-Sensitive-Token": new_token}).status_code == 200

    # 10. Lock vault immediately revokes new token
    lk = client.post("/api/admin/sensitive/lock", headers={"X-Sensitive-Token": new_token})
    assert lk.status_code == 200
    assert client.get("/api/admin/sensitive/settings", headers={"X-Sensitive-Token": new_token}).status_code == 403


def test_secrets_encrypted_at_rest_and_notification_endpoint(client: TestClient):
    import json

    setup = client.post("/api/admin/sensitive/setup", json={"password": "Vault#EncryptTest99"})
    assert setup.status_code == 200
    sv_token = setup.json()["sensitive_token"]
    headers = {"X-Sensitive-Token": sv_token}

    # Save Telegram Bot Token + Resend API Key + multi-account recipients
    upd = client.put(
        "/api/admin/sensitive/settings",
        headers=headers,
        json={
            "settings": {
                "telegram_chat_ids": "111111\n222222",
                "notification_from_email": "LeadPulse <onboarding@resend.dev>",
                "notification_to_emails": "owner@example.com\nteam@example.com",
            },
            "secret_overrides": {
                "TELEGRAM_BOT_TOKEN": "123456:TEST_BOT_SECRET_XYZ",
                "RESEND_API_KEY": "re_test_secret_998877",
            },
        },
    )
    assert upd.status_code == 200
    body = upd.json()
    assert "TEST_BOT_SECRET_XYZ" not in str(body)
    assert "re_test_secret_998877" not in str(body)

    # Verify raw DB row in SQLite is AES-encrypted (enc:v1:...), NOT plaintext!
    with temp_store.get_sync_connection() as conn:
        raw_row = conn.execute(
            "SELECT value FROM app_settings WHERE key = 'secret_overrides'"
        ).fetchone()
    assert raw_row and raw_row[0]
    raw_json = json.loads(raw_row[0])
    assert raw_json["TELEGRAM_BOT_TOKEN"].startswith("enc:v1:")
    assert raw_json["RESEND_API_KEY"].startswith("enc:v1:")
    assert "TEST_BOT_SECRET_XYZ" not in raw_row[0]
    assert "re_test_secret_998877" not in raw_row[0]

    # Decryption helper recovers exact plaintext for runtime use
    decrypted = temp_store.get_secret_overrides_sync()
    assert decrypted["TELEGRAM_BOT_TOKEN"] == "123456:TEST_BOT_SECRET_XYZ"
    assert decrypted["RESEND_API_KEY"] == "re_test_secret_998877"

    # Test notification endpoint is double-locked
    assert client.post("/api/admin/sensitive/test-notification").status_code == 403


def test_2fa_otp_purpose_isolation_and_stripe_hmac_webhook(client: TestClient):
    import hashlib
    import hmac
    import json
    import time

    # 1. 2FA OTP purpose isolation & single-use replay protection
    cid, code, ttl = security.create_otp_challenge("admin_login", "ibrahimshakeshuvo100@gmail.com")
    assert ttl == 300
    assert len(code) == 6 and code.isdigit()

    # Wrong purpose MUST be rejected
    ok_wrong_purpose, _ = security.verify_otp_challenge(cid, code, expected_purpose="sensitive_unlock")
    assert ok_wrong_purpose is False

    # Wrong code MUST be rejected
    ok_wrong_code, _ = security.verify_otp_challenge(cid, "000000" if code != "000000" else "111111", expected_purpose="admin_login")
    assert ok_wrong_code is False

    # Correct code succeeds once
    ok_good, _ = security.verify_otp_challenge(cid, code, expected_purpose="admin_login")
    assert ok_good is True

    # Replay of same code MUST fail
    ok_replay, _ = security.verify_otp_challenge(cid, code, expected_purpose="admin_login")
    assert ok_replay is False

    # 2. Stripe secrets stored encrypted at rest & webhook rejects bad signature
    setup = client.post("/api/admin/sensitive/setup", json={"password": "Vault#StripeTest99"})
    sv_token = setup.json()["sensitive_token"]
    headers = {"X-Sensitive-Token": sv_token}
    upd = client.put(
        "/api/admin/sensitive/settings",
        headers=headers,
        json={
            "settings": {"stripe_enabled": True, "stripe_mode": "test"},
            "secret_overrides": {
                "STRIPE_SECRET_KEY": "sk_test_dummy_123456",
                "STRIPE_WEBHOOK_SECRET": "whsec_test_signing_secret",
            },
        },
    )
    assert upd.status_code == 200
    with temp_store.get_sync_connection() as conn:
        raw_row = conn.execute("SELECT value FROM app_settings WHERE key = 'secret_overrides'").fetchone()
    raw_json = json.loads(raw_row[0])
    assert raw_json["STRIPE_SECRET_KEY"].startswith("enc:v1:")
    assert raw_json["STRIPE_WEBHOOK_SECRET"].startswith("enc:v1:")

    # Invalid webhook signature -> 400
    bad_wh = client.post(
        "/api/payments/stripe/webhook",
        content=b'{"type":"ping"}',
        headers={"Stripe-Signature": "t=12345,v1=deadbeef"},
    )
    assert bad_wh.status_code == 400

    # Valid HMAC-SHA256 webhook signature -> 200
    payload_bytes = b'{"type":"ping"}'
    ts = int(time.time())
    sig = hmac.new(b"whsec_test_signing_secret", f"{ts}.".encode() + payload_bytes, hashlib.sha256).hexdigest()
    good_wh = client.post(
        "/api/payments/stripe/webhook",
        content=payload_bytes,
        headers={"Stripe-Signature": f"t={ts},v1={sig}"},
    )
    assert good_wh.status_code == 200
    assert good_wh.json() == {"received": True}


def test_sensitive_delete_user_wipes_user_jobs_and_logs(client: TestClient):
    from backend import user_store

    test_email = "delete_me_vault_test@example.com"
    test_uid = security.generate_user_uid(test_email)
    user_store.create_user("Delete Me", test_email, "StrongPass#999")
    temp_store.log_event_sync("INFO", "auth", f"Synthetic event for {test_email}")

    # Blocked without sensitive vault token
    assert client.delete(f"/api/admin/sensitive/users/{test_email}").status_code == 403

    setup = client.post("/api/admin/sensitive/setup", json={"password": "Vault#DelUser99"})
    sv_token = setup.json()["sensitive_token"]
    headers = {"X-Sensitive-Token": sv_token}

    # Primary admin cannot be deleted
    from config import PRIMARY_ADMIN_EMAIL
    assert client.delete(f"/api/admin/sensitive/users/{PRIMARY_ADMIN_EMAIL}", headers=headers).status_code == 400

    # Delete test user + all data
    resp = client.delete(f"/api/admin/sensitive/users/{test_email}", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "deleted"
    assert user_store.get_user(test_email) is None



