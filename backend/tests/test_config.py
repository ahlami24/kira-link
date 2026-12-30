import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr, ValidationError

from app.core.config import Settings


def test_accepts_valid_jwt_secret():
    settings = Settings(
        DATABASE_URL="postgresql+psycopg://test:test@localhost/test",
        JWT_SECRET_KEY=SecretStr("x" * 32),
    )

    assert settings.JWT_ALGORITHM == "HS256"


def test_rejects_short_jwt_secret():
    with pytest.raises(ValidationError):
        Settings(
            DATABASE_URL="postgresql+psycopg://test:test@localhost/test",
            JWT_SECRET_KEY=SecretStr("short"),
        )


def test_rejects_unsupported_jwt_algorithm():
    with pytest.raises(ValidationError):
        Settings(
            DATABASE_URL="postgresql+psycopg://test:test@localhost/test",
            JWT_SECRET_KEY=SecretStr("x" * 32),
            JWT_ALGORITHM="HS512",
        )


def test_recently_rented_display_days_defaults_to_30():
    settings = Settings(
        DATABASE_URL="postgresql+psycopg://test:test@localhost/test",
        JWT_SECRET_KEY=SecretStr("x" * 32),
    )

    assert settings.RECENTLY_RENTED_DISPLAY_DAYS == 30


@pytest.mark.parametrize("days", [0, -1, -30])
def test_rejects_invalid_recently_rented_display_days(days):
    with pytest.raises(ValidationError):
        Settings(
            DATABASE_URL="postgresql+psycopg://test:test@localhost/test",
            JWT_SECRET_KEY=SecretStr("x" * 32),
            RECENTLY_RENTED_DISPLAY_DAYS=days,
        )


def test_photo_storage_settings_defaults():
    settings = Settings(
        DATABASE_URL="postgresql+psycopg://test:test@localhost/test",
        JWT_SECRET_KEY=SecretStr("x" * 32),
    )

    assert settings.STORAGE_PROVIDER == "local"
    assert settings.LOCAL_STORAGE_PATH.name == "uploads"
    assert settings.AZURE_STORAGE_CONNECTION_STRING is None
    assert settings.AZURE_STORAGE_CONTAINER == "listing-photos"
    assert settings.MAX_PHOTO_SIZE_BYTES == 5 * 1024 * 1024
    assert settings.MIN_PHOTOS_PER_LISTING == 2


@pytest.mark.parametrize("minimum", [0, -1])
def test_rejects_non_positive_minimum_photo_count(minimum):
    with pytest.raises(ValidationError):
        Settings(
            DATABASE_URL="postgresql+psycopg://test:test@localhost/test",
            JWT_SECRET_KEY=SecretStr("x" * 32),
            MIN_PHOTOS_PER_LISTING=minimum,
        )


def test_accepts_azure_storage_configuration():
    settings = Settings(
        DATABASE_URL="postgresql+psycopg://test:test@localhost/test",
        JWT_SECRET_KEY=SecretStr("x" * 32),
        STORAGE_PROVIDER="azure",
        AZURE_STORAGE_CONNECTION_STRING="test-connection-string",
    )

    assert settings.STORAGE_PROVIDER == "azure"
    assert (
        settings.AZURE_STORAGE_CONNECTION_STRING.get_secret_value()
        == "test-connection-string"
    )


@pytest.mark.parametrize("provider", ["aws", "gcp", "invalid"])
def test_rejects_unsupported_storage_provider(provider):
    with pytest.raises(ValidationError):
        Settings(
            DATABASE_URL="postgresql+psycopg://test:test@localhost/test",
            JWT_SECRET_KEY=SecretStr("x" * 32),
            STORAGE_PROVIDER=provider,
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("MAX_PHOTO_SIZE_BYTES", 0),
        ("MAX_PHOTO_SIZE_BYTES", -1),
    ],
)
def test_rejects_invalid_photo_limits(field, value):
    with pytest.raises(ValidationError):
        Settings(
            DATABASE_URL="postgresql+psycopg://test:test@localhost/test",
            JWT_SECRET_KEY=SecretStr("x" * 32),
            **{field: value},
        )


def test_totp_encryption_key_is_optional_during_rollout():
    settings = Settings(
        DATABASE_URL="postgresql+psycopg://test:test@localhost/test",
        JWT_SECRET_KEY=SecretStr("x" * 32),
    )

    assert settings.TOTP_ENCRYPTION_KEY is None


def test_accepts_valid_totp_encryption_key():
    key = Fernet.generate_key().decode("ascii")
    settings = Settings(
        DATABASE_URL="postgresql+psycopg://test:test@localhost/test",
        JWT_SECRET_KEY=SecretStr("x" * 32),
        TOTP_ENCRYPTION_KEY=SecretStr(key),
    )

    assert settings.TOTP_ENCRYPTION_KEY is not None
    assert settings.TOTP_ENCRYPTION_KEY.get_secret_value() == key


@pytest.mark.parametrize("key", ["invalid", "x" * 44, "not-a-fernet-key"])
def test_rejects_invalid_totp_encryption_key(key):
    with pytest.raises(ValidationError):
        Settings(
            DATABASE_URL="postgresql+psycopg://test:test@localhost/test",
            JWT_SECRET_KEY=SecretStr("x" * 32),
            TOTP_ENCRYPTION_KEY=SecretStr(key),
        )
