"""Move stored secrets to the current CREDENTIALS_ENCRYPTION_KEY.

Older versions derived the encryption key from JWT_SECRET_KEY. Run this module
once after CREDENTIALS_ENCRYPTION_KEY is set and before JWT_SECRET_KEY changes:

    OLD_CREDENTIALS_KEY_MATERIAL=<the JWT_SECRET_KEY value that encrypted the rows> \\
        uv run python -m src.common.secrets_rotation

The same command also works when CREDENTIALS_ENCRYPTION_KEY itself changes: give the
old CREDENTIALS_ENCRYPTION_KEY value in OLD_CREDENTIALS_KEY_MATERIAL. Rows that already
use the current key are left unchanged, so the command is safe to run again.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from src.common.database.connection import SessionLocal
from src.common.database.repositories import (
    TargetHttpAuthSecretRepository,
    UserProviderCredentialRepository,
    UserServiceCredentialRepository,
)
from src.common.secrets import fernet_from_key_material, reencrypt_secret

OLD_KEY_ENV = "OLD_CREDENTIALS_KEY_MATERIAL"


@dataclass
class RotationResult:
    """Counts of the rows that the rotation looked at."""

    updated: int = 0
    unchanged: int = 0
    failed: list[str] = field(default_factory=list)


def reencrypt_stored_secrets(db: Session, old_key_material: str) -> RotationResult:
    """Encrypt every stored secret again with the current key.

    Args:
        db: Database session. The caller commits.
        old_key_material: The secret string that the old key was derived from.

    Returns:
        The number of updated and unchanged rows, and the rows that failed.
    """
    old_cipher = fernet_from_key_material(old_key_material)
    result = RotationResult()
    rows = [
        (f"target_http_auth_secrets {row.id}", row, "encrypted_secret")
        for row in TargetHttpAuthSecretRepository.list_all(db)
    ] + [
        (f"user_provider_credentials {row.id}", row, "encrypted_credentials")
        for row in UserProviderCredentialRepository.list_all(db)
    ] + [
        (f"user_service_credentials {row.id}", row, "encrypted_credentials")
        for row in UserServiceCredentialRepository.list_all(db)
    ]
    for label, row, column in rows:
        try:
            new_token = reencrypt_secret(str(getattr(row, column)), old_cipher)
        except ValueError:
            result.failed.append(label)
            continue
        if new_token is None:
            result.unchanged += 1
        else:
            setattr(row, column, new_token)
            result.updated += 1
    db.flush()
    return result


def main() -> int:
    """Run the rotation with the old key material from the environment.

    Returns:
        0 when every row uses the current key at the end, otherwise 1.
    """
    old_key_material = os.environ.get(OLD_KEY_ENV, "")
    if not old_key_material:
        print(f"Set {OLD_KEY_ENV} to the old key value.", file=sys.stderr)
        return 1
    db = SessionLocal()
    try:
        result = reencrypt_stored_secrets(db, old_key_material)
        if result.failed:
            db.rollback()
            print(f"No rows changed. These rows use an unknown key: {', '.join(result.failed)}", file=sys.stderr)
            return 1
        db.commit()
    finally:
        db.close()
    print(f"Updated {result.updated} rows. {result.unchanged} rows already used the current key.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
