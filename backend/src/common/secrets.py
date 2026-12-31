"""Shared helpers for encrypting and masking sensitive user-managed secrets."""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any, Optional

from cryptography.fernet import Fernet, InvalidToken

from src.common.config import get_settings


def fernet_from_key_material(key_material: str) -> Fernet:
    """Build a Fernet cipher from a secret string of any length.

    Args:
        key_material: The secret string. Its SHA-256 digest becomes the Fernet key.

    Returns:
        The Fernet cipher for that key.
    """
    digest = hashlib.sha256(key_material.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _fernet() -> Fernet:
    return fernet_from_key_material(get_settings().credentials_encryption_key)


def encrypt_secret(secret: str) -> str:
    """Encrypt one sensitive string for database storage."""
    return _fernet().encrypt(secret.encode("utf-8")).decode("utf-8")


def decrypt_secret(token: str) -> str:
    """Decrypt one sensitive string from database storage."""
    try:
        return _fernet().decrypt(token.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:  # pragma: no cover - corruption/rotation edge case
        raise ValueError("Stored secret could not be decrypted.") from exc


def reencrypt_secret(token: str, old_cipher: Fernet) -> Optional[str]:
    """Encrypt a stored token again with the current key.

    Args:
        token: A stored token.
        old_cipher: The cipher of the key that the token may still use.

    Returns:
        The new token, or None when the token already uses the current key.

    Raises:
        ValueError: If neither the current key nor the old key can decrypt the token.
    """
    try:
        _fernet().decrypt(token.encode("utf-8"))
        return None
    except InvalidToken:
        pass
    try:
        plain = old_cipher.decrypt(token.encode("utf-8"))
    except InvalidToken as exc:
        raise ValueError("Stored secret could not be decrypted with the current or the old key.") from exc
    return _fernet().encrypt(plain).decode("utf-8")


def encrypt_json_secret(value: dict[str, Any]) -> str:
    """Encrypt a JSON payload for compact credential storage."""
    return encrypt_secret(json.dumps(value))


def decrypt_json_secret(token: str) -> dict[str, Any]:
    """Decrypt a JSON payload used for provider credentials."""
    raw = decrypt_secret(token)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:  # pragma: no cover - corruption edge case
        raise ValueError("Stored secret payload is not valid JSON.") from exc
    if not isinstance(data, dict):
        raise ValueError("Stored secret payload must be a JSON object.")
    return data


def mask_secret(secret: str) -> str:
    """Mask a secret while leaving a short tail visible for user confirmation."""
    tail = secret[-4:] if len(secret) >= 4 else secret
    return f"{'•' * max(4, len(secret) - len(tail))}{tail}"
