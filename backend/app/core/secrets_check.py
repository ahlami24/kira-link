"""Security keys that the running server cannot do without.

Alembic does not need them, so they are enforced at application startup and at
the point of use rather than when settings are loaded.
"""

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.modules.users.models import User
from app.modules.users.totp import decrypt_totp_secret


class SecurityConfigurationError(Exception):
    """A required security key is missing or cannot do its job."""


def require_attempt_hash_key() -> bytes:
    if settings.AUTH_ATTEMPT_HASH_KEY is None:
        raise SecurityConfigurationError("AUTH_ATTEMPT_HASH_KEY is not configured.")
    return settings.AUTH_ATTEMPT_HASH_KEY.get_secret_value().encode()


def require_totp_encryption_key() -> None:
    if settings.TOTP_ENCRYPTION_KEY is None:
        raise SecurityConfigurationError("TOTP_ENCRYPTION_KEY is not configured.")


def verify_security_configuration(db: Session) -> None:
    """Fail unless both keys exist and every stored TOTP secret decrypts."""
    require_attempt_hash_key()
    require_totp_encryption_key()

    rows = db.execute(
        select(User.totp_secret_encrypted, User.totp_pending_secret_encrypted).where(
            or_(
                User.totp_secret_encrypted.is_not(None),
                User.totp_pending_secret_encrypted.is_not(None),
            )
        )
    )
    for row in rows:
        for encrypted_secret in row:
            if encrypted_secret is None:
                continue
            try:
                decrypt_totp_secret(encrypted_secret)
            except ValueError:
                # No chaining: keep ciphertext details out of startup logs.
                raise SecurityConfigurationError(
                    "A stored TOTP secret cannot be decrypted with TOTP_ENCRYPTION_KEY."
                ) from None
