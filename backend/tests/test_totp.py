import pyotp
import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr

from app.core.config import settings
from app.modules.users import totp


@pytest.fixture
def encryption_key(monkeypatch):
    key = Fernet.generate_key().decode("ascii")
    monkeypatch.setattr(
        settings,
        "TOTP_ENCRYPTION_KEY",
        SecretStr(key),
    )
    return key


def test_generate_totp_secret():
    secret = totp.generate_totp_secret()

    assert len(secret) == 32
    assert secret.isascii()
    assert secret.isalnum()


def test_build_totp_provisioning_uri():
    secret = totp.generate_totp_secret()

    uri = totp.build_totp_provisioning_uri(
        secret,
        account_name="admin@example.com",
    )

    assert uri.startswith("otpauth://totp/")
    assert "admin%40example.com" in uri
    assert "issuer=KiraLink" in uri


@pytest.mark.parametrize(
    ("account_name", "issuer_name"),
    [
        ("", "KiraLink"),
        ("   ", "KiraLink"),
        ("admin@example.com", ""),
        ("admin@example.com", "   "),
    ],
)
def test_provisioning_uri_rejects_empty_names(account_name, issuer_name):
    with pytest.raises(ValueError):
        totp.build_totp_provisioning_uri(
            "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP",
            account_name=account_name,
            issuer_name=issuer_name,
        )


def test_encrypt_and_decrypt_totp_secret(encryption_key):
    secret = totp.generate_totp_secret()

    encrypted = totp.encrypt_totp_secret(secret)

    assert encrypted != secret
    assert totp.decrypt_totp_secret(encrypted) == secret


def test_encryption_fails_without_configured_key(monkeypatch):
    monkeypatch.setattr(settings, "TOTP_ENCRYPTION_KEY", None)

    with pytest.raises(totp.TOTPConfigurationError):
        totp.encrypt_totp_secret("JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP")


def test_decryption_fails_without_configured_key(monkeypatch):
    monkeypatch.setattr(settings, "TOTP_ENCRYPTION_KEY", None)

    with pytest.raises(totp.TOTPConfigurationError):
        totp.decrypt_totp_secret("invalid-ciphertext")


def test_decryption_fails_with_wrong_key(encryption_key, monkeypatch):
    encrypted = totp.encrypt_totp_secret("JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP")
    wrong_key = Fernet.generate_key().decode("ascii")

    monkeypatch.setattr(
        settings,
        "TOTP_ENCRYPTION_KEY",
        SecretStr(wrong_key),
    )

    with pytest.raises(ValueError, match="cannot be decrypted"):
        totp.decrypt_totp_secret(encrypted)


def test_decryption_fails_with_corrupted_ciphertext(encryption_key):
    with pytest.raises(ValueError, match="cannot be decrypted"):
        totp.decrypt_totp_secret("not-valid-fernet-ciphertext")


def test_encrypt_rejects_empty_secret(encryption_key):
    with pytest.raises(ValueError, match="must not be empty"):
        totp.encrypt_totp_secret("")


def test_verify_valid_totp_code_returns_counter():
    secret = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
    timestamp = 1_700_000_000
    code = pyotp.TOTP(secret).at(timestamp)

    counter = totp.verify_totp_code(
        secret,
        code,
        timestamp=timestamp,
        valid_window=0,
    )

    assert counter == timestamp // 30


@pytest.mark.parametrize("code", ["", "12345", "1234567", "abcdef", "１２３４５６"])
def test_verify_rejects_malformed_codes(code):
    assert (
        totp.verify_totp_code(
            "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP",
            code,
            timestamp=1_700_000_000,
        )
        is None
    )


def test_verify_rejects_incorrect_code():
    assert (
        totp.verify_totp_code(
            "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP",
            "000000",
            timestamp=1_700_000_000,
            valid_window=0,
        )
        is None
    )


def test_verify_accepts_adjacent_time_step_with_default_window():
    secret = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
    timestamp = 1_700_000_000
    previous_step_timestamp = timestamp - 30
    code = pyotp.TOTP(secret).at(previous_step_timestamp)

    counter = totp.verify_totp_code(
        secret,
        code,
        timestamp=timestamp,
    )

    assert counter == previous_step_timestamp // 30


def test_verify_rejects_code_outside_valid_window():
    secret = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
    timestamp = 1_700_000_000
    old_timestamp = timestamp - 60
    code = pyotp.TOTP(secret).at(old_timestamp)

    assert (
        totp.verify_totp_code(
            secret,
            code,
            timestamp=timestamp,
            valid_window=1,
        )
        is None
    )


def test_verify_rejects_negative_valid_window():
    with pytest.raises(ValueError, match="must not be negative"):
        totp.verify_totp_code(
            "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP",
            "123456",
            timestamp=1_700_000_000,
            valid_window=-1,
        )
