import time

import pyotp
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings


class TOTPConfigurationError(RuntimeError):
    """Raised when TOTP encryption is not configured correctly."""


def _get_fernet() -> Fernet:
    key = settings.TOTP_ENCRYPTION_KEY
    if key is None:
        raise TOTPConfigurationError(
            "TOTP_ENCRYPTION_KEY must be configured before using administrator MFA."
        )

    try:
        return Fernet(key.get_secret_value().encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        raise TOTPConfigurationError("TOTP_ENCRYPTION_KEY is invalid.") from None


def generate_totp_secret() -> str:
    """Generate a new random Base32 TOTP secret."""
    return pyotp.random_base32()


def build_totp_provisioning_uri(
    secret: str,
    *,
    account_name: str,
    issuer_name: str = "KiraLink",
) -> str:
    """Build the URI that authenticator apps use to enroll an account."""
    if not account_name.strip() or not issuer_name.strip():
        raise ValueError("Account name and issuer name must not be empty.")

    return pyotp.TOTP(secret).provisioning_uri(
        name=account_name,
        issuer_name=issuer_name,
    )


def encrypt_totp_secret(secret: str) -> str:
    """Encrypt a TOTP secret for database storage."""
    if not secret:
        raise ValueError("TOTP secret must not be empty.")

    return _get_fernet().encrypt(secret.encode("utf-8")).decode("ascii")


def decrypt_totp_secret(encrypted_secret: str) -> str:
    """Decrypt a TOTP secret retrieved from database storage."""
    try:
        return _get_fernet().decrypt(encrypted_secret.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeEncodeError, UnicodeDecodeError):
        raise ValueError("Stored TOTP secret cannot be decrypted.") from None


def verify_totp_code(
    secret: str,
    code: str,
    *,
    timestamp: int | None = None,
    valid_window: int = 1,
) -> int | None:
    """
    Verify a six-digit TOTP code and return its matching time-step.

    The caller must persistently reject previously accepted time-steps to
    prevent replay. A one-step window accommodates small clock differences.
    """
    if not code.isascii() or not code.isdigit() or len(code) != 6:
        return None

    if valid_window < 0:
        raise ValueError("valid_window must not be negative.")

    current_time = int(time.time()) if timestamp is None else timestamp
    totp = pyotp.TOTP(secret)

    for offset in range(-valid_window, valid_window + 1):
        matched_time = current_time + offset * totp.interval
        if matched_time < 0:
            continue

        if totp.verify(code, for_time=matched_time):
            return matched_time // totp.interval

    return None
