"""
Authenticated encryption at rest for Sensitive Vault API keys & secrets.

Uses Fernet (AES-128-CBC + HMAC-SHA256) when `cryptography` is installed, with a
server-local master key (VAULT_MASTER_KEY env var or 0600 keyfile in data/.vault.key)
that is NEVER stored inside the database itself.
"""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
from pathlib import Path
from typing import Optional

_ENC_PREFIX = "enc:v1:"
_KEY_FILE = Path(__file__).resolve().parent.parent / "data" / ".vault.key"
_cached_fernet = None


def _derive_fernet_key(secret_material: bytes) -> bytes:
    digest = hashlib.sha256(secret_material).digest()
    return base64.urlsafe_b64encode(digest)


def _load_or_create_master_key() -> bytes:
    env_key = (os.getenv("VAULT_MASTER_KEY") or "").strip()
    if env_key:
        return _derive_fernet_key(env_key.encode("utf-8"))

    _KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    if _KEY_FILE.exists():
        raw = _KEY_FILE.read_bytes().strip()
        if raw:
            return _derive_fernet_key(raw)

    # Generate a fresh 256-bit random key stored outside the database
    raw = secrets.token_bytes(32)
    _KEY_FILE.write_bytes(base64.urlsafe_b64encode(raw))
    try:
        os.chmod(_KEY_FILE, 0o600)
    except OSError:
        pass
    return _derive_fernet_key(_KEY_FILE.read_bytes().strip())


def _get_fernet():
    global _cached_fernet
    if _cached_fernet is not None:
        return _cached_fernet
    from cryptography.fernet import Fernet  # type: ignore

    _cached_fernet = Fernet(_load_or_create_master_key())
    return _cached_fernet


def is_encrypted_value(value: Optional[str]) -> bool:
    return isinstance(value, str) and value.startswith(_ENC_PREFIX)


def encrypt_secret(plaintext: str) -> str:
    """Encrypts a plaintext secret for database storage."""
    clean = (plaintext or "").strip()
    if not clean:
        return ""
    if clean.startswith(_ENC_PREFIX):
        return clean
    token = _get_fernet().encrypt(clean.encode("utf-8")).decode("ascii")
    return f"{_ENC_PREFIX}{token}"


def decrypt_secret(stored: str) -> str:
    """Decrypts a database-stored secret back to plaintext (supports legacy plaintext seamlessly)."""
    clean = (stored or "").strip()
    if not clean:
        return ""
    if not clean.startswith(_ENC_PREFIX):
        return clean
    token = clean[len(_ENC_PREFIX):].encode("ascii")
    try:
        return _get_fernet().decrypt(token).decode("utf-8")
    except Exception:
        return ""
