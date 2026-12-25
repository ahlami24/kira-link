from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest

from app.core.config import settings
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_access_token,
    hash_password,
    hash_refresh_token,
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
    user_id = str(uuid4())
    session_id = str(uuid4())

    token = create_access_token(user_id, session_id)
    payload = decode_access_token(token)

    assert payload["sub"] == user_id
    assert payload["sid"] == session_id
    assert "exp" in payload


def test_reject_expired_token():
    expired_token = jwt.encode(
        {
            "sub": str(uuid4()),
            "sid": str(uuid4()),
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
            "sub": str(uuid4()),
            "sid": str(uuid4()),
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
            "sid": str(uuid4()),
            "exp": datetime.now(UTC) + timedelta(minutes=30),
        },
        settings.JWT_SECRET_KEY.get_secret_value(),
        algorithm=settings.JWT_ALGORITHM,
    )

    with pytest.raises(jwt.MissingRequiredClaimError):
        decode_access_token(token)


def test_reject_token_missing_session_id():
    token = jwt.encode(
        {
            "sub": str(uuid4()),
            "exp": datetime.now(UTC) + timedelta(minutes=30),
        },
        settings.JWT_SECRET_KEY.get_secret_value(),
        algorithm=settings.JWT_ALGORITHM,
    )

    with pytest.raises(jwt.MissingRequiredClaimError):
        decode_access_token(token)


def test_create_refresh_token_generates_unique_tokens():
    first_token = create_refresh_token()
    second_token = create_refresh_token()

    assert first_token != second_token
    assert len(first_token) >= 40


def test_hash_refresh_token_returns_sha256_hex_digest():
    token = create_refresh_token()

    token_hash = hash_refresh_token(token)

    assert len(token_hash) == 64
    assert all(character in "0123456789abcdef" for character in token_hash)


def test_hash_refresh_token_is_deterministic():
    token = create_refresh_token()

    assert hash_refresh_token(token) == hash_refresh_token(token)


def test_different_refresh_tokens_produce_different_hashes():
    first_hash = hash_refresh_token(create_refresh_token())
    second_hash = hash_refresh_token(create_refresh_token())

    assert first_hash != second_hash


def test_refresh_token_hash_does_not_equal_plaintext_token():
    token = create_refresh_token()

    assert hash_refresh_token(token) != token
