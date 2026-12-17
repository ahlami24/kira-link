from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.core.config import settings
from app.core.dependencies import (
    get_current_admin,
    get_current_user,
    get_optional_current_user,
)
from app.core.security import create_access_token
from app.modules.users.models import User


def bearer_credentials(token):
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


def test_optional_current_user_returns_none_without_credentials(db_session):
    assert get_optional_current_user(None, db_session) is None


def test_optional_current_user_returns_active_user(db_session):
    user = User(
        full_name="Active User",
        phone_number="+251912345680",
        password_hash="test-hash",
    )
    db_session.add(user)
    db_session.commit()
    credentials = bearer_credentials(create_access_token(str(user.id)))

    assert get_optional_current_user(credentials, db_session) is user


def test_current_user_returns_active_user_with_valid_credentials(db_session):
    user = User(
        full_name="Authenticated User",
        phone_number="+251912345682",
        password_hash="test-hash",
    )
    db_session.add(user)
    db_session.commit()
    credentials = bearer_credentials(create_access_token(str(user.id)))

    assert get_current_user(credentials, db_session) is user


@pytest.mark.parametrize(
    "token",
    [
        "malformed-token",
        jwt.encode(
            {
                "sub": "00000000-0000-0000-0000-000000000001",
                "exp": datetime.now(UTC) - timedelta(minutes=1),
            },
            settings.JWT_SECRET_KEY.get_secret_value(),
            algorithm=settings.JWT_ALGORITHM,
        ),
        jwt.encode(
            {
                "sub": "00000000-0000-0000-0000-000000000001",
                "exp": datetime.now(UTC) + timedelta(minutes=30),
            },
            "wrong-secret-" + "x" * 32,
            algorithm=settings.JWT_ALGORITHM,
        ),
        create_access_token("not-a-uuid"),
        create_access_token("00000000-0000-0000-0000-000000000001"),
    ],
    ids=[
        "malformed",
        "expired",
        "invalid-signature",
        "invalid-subject",
        "unknown-user",
    ],
)
def test_optional_current_user_rejects_invalid_tokens(db_session, token):
    with pytest.raises(HTTPException) as exc_info:
        get_optional_current_user(bearer_credentials(token), db_session)

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Invalid or expired authentication token."
    assert exc_info.value.headers == {"WWW-Authenticate": "Bearer"}


def test_optional_current_user_rejects_inactive_user(db_session):
    user = User(
        full_name="Inactive User",
        phone_number="+251912345681",
        password_hash="test-hash",
        is_active=False,
    )
    db_session.add(user)
    db_session.commit()
    credentials = bearer_credentials(create_access_token(str(user.id)))

    with pytest.raises(HTTPException) as exc_info:
        get_optional_current_user(credentials, db_session)

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Invalid or expired authentication token."
    assert exc_info.value.headers == {"WWW-Authenticate": "Bearer"}


def test_current_user_still_rejects_missing_credentials(db_session):
    with pytest.raises(HTTPException) as exc_info:
        get_current_user(None, db_session)

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Invalid or expired authentication token."
    assert exc_info.value.headers == {"WWW-Authenticate": "Bearer"}


def test_admin_user_is_allowed(db_session):
    admin = User(
        full_name="Admin User",
        phone_number="+251912345678",
        password_hash="test-hash",
        is_admin=True,
    )

    db_session.add(admin)
    db_session.commit()

    result = get_current_admin(admin)

    assert result is admin


def test_regular_user_is_forbidden(db_session):
    user = User(
        full_name="Regular User",
        phone_number="+251912345679",
        password_hash="test-hash",
        is_admin=False,
    )

    db_session.add(user)
    db_session.commit()

    with pytest.raises(HTTPException) as exc_info:
        get_current_admin(user)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "Administrator privileges required."
