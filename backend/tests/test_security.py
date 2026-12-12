from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.config import settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_hash_password_does_not_return_plaintext():
    password = "securepass123"

    hashed = hash_password(password)

    assert hashed != password


def test_verify_correct_password():
    password = "securepass123"
    hashed = hash_password(password)

    assert verify_password(password, hashed) is True


def test_reject_incorrect_password():
    hashed = hash_password("securepass123")

    assert verify_password("wrongpassword", hashed) is False


def test_same_password_produces_different_hashes():
    password = "securepass123"

    first_hash = hash_password(password)
    second_hash = hash_password(password)

    assert first_hash != second_hash
    assert verify_password(password, first_hash)
    assert verify_password(password, second_hash)


def test_create_and_decode_access_token():
    user_id = "test-user-123"

    token = create_access_token(user_id)
    payload = decode_access_token(token)

    assert payload["sub"] == user_id
    assert "exp" in payload


def test_reject_expired_token():
    expired_token = jwt.encode(
        {
            "sub": "test-user-123",
            "exp": datetime.now(UTC) - timedelta(minutes=1),
        },
        settings.JWT_SECRET_KEY.get_secret_value(),
        algorithm=settings.JWT_ALGORITHM,
    )

    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(expired_token)


def test_reject_token_signed_with_wrong_secret():
    token = jwt.encode(
        {
            "sub": "test-user-123",
            "exp": datetime.now(UTC) + timedelta(minutes=30),
        },
        "x" * 32,
        algorithm=settings.JWT_ALGORITHM,
    )

    with pytest.raises(jwt.InvalidTokenError):
        decode_access_token(token)


def test_reject_token_missing_subject():
    token = jwt.encode(
        {
            "exp": datetime.now(UTC) + timedelta(minutes=30),
        },
        settings.JWT_SECRET_KEY.get_secret_value(),
        algorithm=settings.JWT_ALGORITHM,
    )

    with pytest.raises(jwt.MissingRequiredClaimError):
        decode_access_token(token)
