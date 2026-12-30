"""
Integration tests for moving stored secrets to the current encryption key.
"""

import pytest

from src.common.database.repositories import (
    TargetHttpAuthSecretRepository,
    UserProviderCredentialRepository,
    UserServiceCredentialRepository,
)
from src.common.secrets import decrypt_json_secret, decrypt_secret, encrypt_secret, fernet_from_key_material
from src.common.secrets_rotation import reencrypt_stored_secrets

OLD_KEY_MATERIAL = "old-jwt-secret-that-encrypted-the-rows"


def _old_token(plain: str) -> str:
    return fernet_from_key_material(OLD_KEY_MATERIAL).encrypt(plain.encode()).decode()


@pytest.mark.integration
class TestReencryptStoredSecrets:
    """Tests for reencrypt_stored_secrets."""

    def test_moves_every_stored_secret_to_current_key(self, test_db, test_user, sample_target):
        TargetHttpAuthSecretRepository.upsert(test_db, sample_target.id, _old_token("target-key"))
        UserProviderCredentialRepository.upsert(test_db, test_user.id, "openai", _old_token('{"api_key": "p"}'))
        UserServiceCredentialRepository.upsert(test_db, test_user.id, "serper", _old_token('{"api_key": "s"}'))

        result = reencrypt_stored_secrets(test_db, OLD_KEY_MATERIAL)

        assert (result.updated, result.unchanged, result.failed) == (3, 0, [])
        target_row = TargetHttpAuthSecretRepository.get_by_target_id(test_db, sample_target.id)
        assert decrypt_secret(target_row.encrypted_secret) == "target-key"
        provider_row = UserProviderCredentialRepository.get_by_user_and_provider(test_db, test_user.id, "openai")
        assert decrypt_json_secret(provider_row.encrypted_credentials) == {"api_key": "p"}
        service_row = UserServiceCredentialRepository.get_by_user_and_service(test_db, test_user.id, "serper")
        assert decrypt_json_secret(service_row.encrypted_credentials) == {"api_key": "s"}

    def test_second_run_leaves_rows_unchanged(self, test_db, sample_target):
        TargetHttpAuthSecretRepository.upsert(test_db, sample_target.id, encrypt_secret("target-key"))

        result = reencrypt_stored_secrets(test_db, OLD_KEY_MATERIAL)

        assert (result.updated, result.unchanged, result.failed) == (0, 1, [])

    def test_reports_row_with_unknown_key(self, test_db, sample_target):
        unknown = fernet_from_key_material("unknown").encrypt(b"x").decode()
        row = TargetHttpAuthSecretRepository.upsert(test_db, sample_target.id, unknown)

        result = reencrypt_stored_secrets(test_db, OLD_KEY_MATERIAL)

        assert result.failed == [f"target_http_auth_secrets {row.id}"]
