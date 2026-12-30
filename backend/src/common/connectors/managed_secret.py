"""Helpers for connector secrets that are stored outside endpoint_config.

A connector sets ``managed_secret_field`` (for example ``"api_key"``) to use
these helpers. The secret value is removed from endpoint_config before the
target is saved, and it is stored encrypted in the target secret table.
endpoint_config keeps only a status entry with ``is_configured`` and a
masked value. The secret is decrypted only when the connector is built.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from src.common.connectors.base import managed_secret_status_key
from src.common.database.repositories import TargetHttpAuthSecretRepository
from src.common.secrets import decrypt_secret, mask_secret


def prepare_managed_secret_config_for_storage(
    config: Optional[Dict[str, Any]],
    field_name: str,
    *,
    has_existing_secret: bool,
) -> tuple[Dict[str, Any], Optional[str], bool]:
    """Remove the secret from config and return the config that is safe to save.

    Args:
        config: The endpoint_config sent by the client.
        field_name: The managed secret field, such as "api_key".
        has_existing_secret: True when the target already has a saved secret.

    Returns:
        A tuple of (config to save, new secret value or None, keep secret).

    Raises:
        ValueError: If there is no new value and no saved secret.
    """
    next_config = copy.deepcopy(config or {})
    status_key = managed_secret_status_key(field_name)
    raw_value = next_config.pop(field_name, None)
    status = next_config.pop(status_key, None)
    secret_value = raw_value.strip() if isinstance(raw_value, str) else ""

    if secret_value:
        next_config[status_key] = {
            "is_configured": True,
            "masked_value": mask_secret(secret_value),
        }
        return next_config, secret_value, True

    if has_existing_secret and isinstance(status, dict) and status.get("is_configured"):
        next_config[status_key] = {
            "is_configured": True,
            "masked_value": str(status.get("masked_value") or ""),
        }
        return next_config, None, True

    raise ValueError(f"{field_name} is required in endpoint_config.")


def resolve_managed_secret_config(
    config: Optional[Dict[str, Any]],
    field_name: str,
    *,
    target_id: Optional[Any] = None,
    db: Optional[Session] = None,
) -> Dict[str, Any]:
    """Put the decrypted secret back into config for the connector.

    A value that is already in config (for example a new key sent to the
    test connection route) is used as it is.

    Args:
        config: The endpoint_config of the target or request.
        field_name: The managed secret field, such as "api_key".
        target_id: The target that owns the saved secret.
        db: Database session used to read the saved secret.

    Returns:
        A copy of config with the secret in ``field_name`` and without the
        status entry.

    Raises:
        ValueError: If the status says a secret is saved but none is found.
    """
    next_config = copy.deepcopy(config or {})
    status = next_config.pop(managed_secret_status_key(field_name), None)
    value = next_config.get(field_name)
    if isinstance(value, str) and value.strip():
        return next_config

    if isinstance(status, dict) and status.get("is_configured"):
        if target_id is None or db is None:
            raise ValueError(f"A saved {field_name} is configured but no target context was provided.")
        secret_row = TargetHttpAuthSecretRepository.get_by_target_id(db, target_id)
        if not secret_row:
            raise ValueError(f"A saved {field_name} is configured but none was found for this target.")
        next_config[field_name] = decrypt_secret(secret_row.encrypted_secret)

    return next_config
