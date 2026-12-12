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
