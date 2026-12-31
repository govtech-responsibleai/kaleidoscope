"""
Unit tests for the startup check of secret settings.
"""

import logging

import pytest

from src.common.config import Settings
from src.common.startup_checks import (
    StartupSettingsError,
    check_startup_settings,
    find_settings_problems,
)

STRONG_JWT = "j" * 43
STRONG_ADMIN_KEY = "a" * 43
STRONG_ENCRYPTION_KEY = "e" * 43
STRONG_DATABASE_URL = "postgresql://kaleidoscope:" + "p" * 43 + "@db:5432/kaleidoscope"


def make_settings(**overrides) -> Settings:
    """Build settings with strong secrets, then apply overrides."""
    values = {
        "jwt_secret_key": STRONG_JWT,
        "admin_api_key": STRONG_ADMIN_KEY,
        "credentials_encryption_key": STRONG_ENCRYPTION_KEY,
        "database_url": STRONG_DATABASE_URL,
        "seed_admin_username": None,
        "seed_admin_password": None,
        "dev_mode": False,
    }
    values.update(overrides)
    return Settings(**values)


@pytest.mark.unit
class TestCheckStartupSettings:
    """Tests for check_startup_settings and find_settings_problems."""

    def test_accepts_strong_secrets(self, caplog):
        with caplog.at_level(logging.WARNING):
            check_startup_settings(make_settings())

        assert find_settings_problems(make_settings()) == []
        assert caplog.records == []

    def test_accepts_sqlite_url_without_password(self):
        assert find_settings_problems(make_settings(database_url="sqlite:///./local.db")) == []

    @pytest.mark.parametrize(
        ("field", "value", "name"),
        [
            ("jwt_secret_key", "", "JWT_SECRET_KEY"),
            ("jwt_secret_key", "dev-jwt-secret", "JWT_SECRET_KEY"),
            ("jwt_secret_key", "short-secret", "JWT_SECRET_KEY"),
            ("admin_api_key", "", "ADMIN_API_KEY"),
            ("admin_api_key", "dev-admin-key", "ADMIN_API_KEY"),
            ("admin_api_key", "short-key", "ADMIN_API_KEY"),
            ("credentials_encryption_key", "", "CREDENTIALS_ENCRYPTION_KEY"),
            ("credentials_encryption_key", "changeme", "CREDENTIALS_ENCRYPTION_KEY"),
            ("credentials_encryption_key", "short-key", "CREDENTIALS_ENCRYPTION_KEY"),
            ("database_url", "postgresql://kaleidoscope@db:5432/kaleidoscope", "DATABASE_URL"),
            ("database_url", "postgresql://kaleidoscope:kaleidoscope_dev_password@db:5432/kaleidoscope", "DATABASE_URL"),
            ("database_url", "postgresql://kaleidoscope:short@db:5432/kaleidoscope", "DATABASE_URL"),
        ],
    )
    def test_refuses_missing_published_or_short_secret(self, field, value, name):
        settings = make_settings(**{field: value})

        with pytest.raises(StartupSettingsError) as exc_info:
            check_startup_settings(settings)

        message = str(exc_info.value)
        assert name in message
        assert "generate_secret.py" in message
        if value:
            assert value not in message

    def test_refuses_encryption_key_equal_to_jwt_secret(self):
        settings = make_settings(credentials_encryption_key=STRONG_JWT)

        with pytest.raises(StartupSettingsError, match="CREDENTIALS_ENCRYPTION_KEY must be different"):
            check_startup_settings(settings)

    def test_refuses_published_seed_admin_password(self):
        settings = make_settings(seed_admin_username="admin", seed_admin_password="change-me")

        with pytest.raises(StartupSettingsError, match="SEED_ADMIN_PASSWORD"):
            check_startup_settings(settings)

    def test_reports_every_problem(self):
        settings = make_settings(jwt_secret_key="dev-jwt-secret", admin_api_key="dev-admin-key")

        problems = find_settings_problems(settings)

        assert len(problems) == 2

    def test_dev_mode_allows_dev_values_with_warning(self, caplog):
        settings = make_settings(jwt_secret_key="dev-jwt-secret", admin_api_key="", dev_mode=True)

        with caplog.at_level(logging.WARNING):
            check_startup_settings(settings)

        warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
        assert any("DEV_MODE is true" in message for message in warnings)
        assert any("JWT_SECRET_KEY" in message for message in warnings)
        assert any("ADMIN_API_KEY" in message for message in warnings)
