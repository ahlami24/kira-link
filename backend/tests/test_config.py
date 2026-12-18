import pytest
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
    assert settings.MAX_PHOTOS_PER_LISTING == 5


def test_accepts_custom_photo_count_limits():
    settings = Settings(
        DATABASE_URL="postgresql+psycopg://test:test@localhost/test",
        JWT_SECRET_KEY=SecretStr("x" * 32),
        MIN_PHOTOS_PER_LISTING=3,
        MAX_PHOTOS_PER_LISTING=8,
    )

    assert settings.MIN_PHOTOS_PER_LISTING == 3
    assert settings.MAX_PHOTOS_PER_LISTING == 8


@pytest.mark.parametrize("minimum", [0, -1])
def test_rejects_non_positive_minimum_photo_count(minimum):
    with pytest.raises(ValidationError):
        Settings(
            DATABASE_URL="postgresql+psycopg://test:test@localhost/test",
            JWT_SECRET_KEY=SecretStr("x" * 32),
            MIN_PHOTOS_PER_LISTING=minimum,
        )


def test_rejects_minimum_photo_count_greater_than_maximum():
    with pytest.raises(
        ValidationError,
        match=(
            "MIN_PHOTOS_PER_LISTING must be less than or equal to "
            "MAX_PHOTOS_PER_LISTING"
        ),
    ):
        Settings(
            DATABASE_URL="postgresql+psycopg://test:test@localhost/test",
            JWT_SECRET_KEY=SecretStr("x" * 32),
            MIN_PHOTOS_PER_LISTING=6,
            MAX_PHOTOS_PER_LISTING=5,
        )


def test_accepts_equal_minimum_and_maximum_photo_counts():
    settings = Settings(
        DATABASE_URL="postgresql+psycopg://test:test@localhost/test",
        JWT_SECRET_KEY=SecretStr("x" * 32),
        MIN_PHOTOS_PER_LISTING=5,
        MAX_PHOTOS_PER_LISTING=5,
    )

    assert settings.MIN_PHOTOS_PER_LISTING == settings.MAX_PHOTOS_PER_LISTING == 5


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
        ("MAX_PHOTOS_PER_LISTING", 0),
        ("MAX_PHOTOS_PER_LISTING", -1),
    ],
)
def test_rejects_invalid_photo_limits(field, value):
    with pytest.raises(ValidationError):
        Settings(
            DATABASE_URL="postgresql+psycopg://test:test@localhost/test",
            JWT_SECRET_KEY=SecretStr("x" * 32),
            **{field: value},
        )
