"""
Startup checks for the secrets that the backend needs.

The backend refuses to start when a secret is missing, too short, or equal to
an example value from this repository. When DEV_MODE is true, the backend
starts and logs a warning for each problem.
"""

import logging
from typing import List, Optional

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from src.common.config import Settings

logger = logging.getLogger(__name__)

MIN_SECRET_LENGTH = 32
MIN_DATABASE_PASSWORD_LENGTH = 16
MIN_SEED_ADMIN_PASSWORD_LENGTH = 12

# Values that this repository published as defaults or examples. Anyone can
# read them, so the backend must not run with them outside dev mode.
KNOWN_DEV_VALUES = frozenset({
    "dev",
    "dev-jwt-secret",
    "dev-admin-key",
    "kaleidoscope_dev_password",
    "change-me",
    "changeme",
    "password",
})

SETUP_HINT = (
    "Generate values with 'python3 scripts/generate_secret.py' in backend/. "
    "Put them in backend/.env for Docker Compose and local runs, or in the "
    "deployment environment (backend/.env.default for Airbase). "
    "For local development only, set DEV_MODE=true to start anyway."
)


class StartupSettingsError(RuntimeError):
    """Raised when the backend must not start with the current settings."""


def _check_value(name: str, value: Optional[str], min_length: int) -> Optional[str]:
    """Return a problem description for one secret, or None when it is acceptable.

    Args:
        name: Environment variable name, used in the message.
        value: The configured value.
        min_length: The shortest length that is accepted.

    Returns:
        A message that names the problem, or None. The message never contains the value.
    """
    if not value or not value.strip():
        return f"{name} is not set."
    if value.strip().lower() in KNOWN_DEV_VALUES:
        return f"{name} uses a published example value."
    if len(value) < min_length:
        return f"{name} is shorter than {min_length} characters."
    return None


def _database_password_problem(database_url: str) -> Optional[str]:
    """Return a problem description for the password in DATABASE_URL, or None.

    SQLite URLs do not need a password.

    Args:
        database_url: The configured SQLAlchemy database URL.

    Returns:
        A message that names the problem, or None.
    """
    try:
        url = make_url(database_url)
    except ArgumentError:
        return "DATABASE_URL is not a valid database URL."
    if url.get_backend_name() == "sqlite":
        return None
    return _check_value("The password in DATABASE_URL", url.password, MIN_DATABASE_PASSWORD_LENGTH)


def find_settings_problems(settings: Settings) -> List[str]:
    """List the secret settings that are not safe to run with.

    Args:
        settings: The application settings.

    Returns:
        One message for each problem. The list is empty when all secrets are acceptable.
    """
    problems = [
        _check_value("JWT_SECRET_KEY", settings.jwt_secret_key, MIN_SECRET_LENGTH),
        _check_value("ADMIN_API_KEY", settings.admin_api_key, MIN_SECRET_LENGTH),
        _check_value("CREDENTIALS_ENCRYPTION_KEY", settings.credentials_encryption_key, MIN_SECRET_LENGTH),
        _database_password_problem(settings.database_url),
    ]
    if settings.credentials_encryption_key and settings.credentials_encryption_key == settings.jwt_secret_key:
        problems.append("CREDENTIALS_ENCRYPTION_KEY must be different from JWT_SECRET_KEY.")
    if settings.seed_admin_password:
        problems.append(
            _check_value("SEED_ADMIN_PASSWORD", settings.seed_admin_password, MIN_SEED_ADMIN_PASSWORD_LENGTH)
        )
    return [problem for problem in problems if problem]


def check_startup_settings(settings: Settings) -> None:
    """Stop startup when a secret is not safe, unless DEV_MODE is true.

    Args:
        settings: The application settings.

    Raises:
        StartupSettingsError: If a secret has a problem and DEV_MODE is false.
    """
    problems = find_settings_problems(settings)

    if settings.dev_mode:
        logger.warning(
            "DEV_MODE is true. Use it only on your own machine. "
            "Do not use DEV_MODE on a host that other people can reach."
        )
        for problem in problems:
            logger.warning("DEV_MODE allows this setting: %s", problem)
        return

    if problems:
        details = " ".join(problems)
        raise StartupSettingsError(f"The backend cannot start. {details} {SETUP_HINT}")
