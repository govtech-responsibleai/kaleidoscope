"""
Unit tests for the encryption of stored secrets.
"""

from unittest.mock import patch

import pytest

from src.common.config import get_settings
from src.common.secrets import (
    decrypt_secret,
    encrypt_secret,
    fernet_from_key_material,
    reencrypt_secret,
)


@pytest.mark.unit
class TestStoredSecretEncryption:
    """Tests for encrypt_secret, decrypt_secret and reencrypt_secret."""

    def test_round_trip_uses_encryption_key(self):
        token = encrypt_secret("target-api-key")

        assert decrypt_secret(token) == "target-api-key"
        assert fernet_from_key_material(get_settings().credentials_encryption_key).decrypt(token.encode()) == b"target-api-key"

    def test_jwt_secret_change_keeps_stored_secrets(self):
        token = encrypt_secret("target-api-key")
        settings = get_settings().model_copy(update={"jwt_secret_key": "a-new-login-secret-" + "x" * 32})

        with patch("src.common.secrets.get_settings", return_value=settings):
            assert decrypt_secret(token) == "target-api-key"

    def test_reencrypt_moves_old_token_to_current_key(self):
        old_cipher = fernet_from_key_material("old-key-material")
        old_token = old_cipher.encrypt(b"target-api-key").decode()

        new_token = reencrypt_secret(old_token, old_cipher)

        assert new_token is not None
        assert decrypt_secret(new_token) == "target-api-key"

    def test_reencrypt_skips_token_with_current_key(self):
        token = encrypt_secret("target-api-key")

        assert reencrypt_secret(token, fernet_from_key_material("old-key-material")) is None

    def test_reencrypt_rejects_token_with_unknown_key(self):
        token = fernet_from_key_material("some-other-key").encrypt(b"x").decode()

        with pytest.raises(ValueError):
            reencrypt_secret(token, fernet_from_key_material("old-key-material"))
