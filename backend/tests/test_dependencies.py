from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.core.config import settings
from app.core.dependencies import (
    ADMIN_MFA_MAX_AGE,
    get_current_admin,
    get_current_auth_session,
    get_current_user,
    get_optional_auth_session,
    get_optional_current_user,
    has_admin_access,
)
from app.core.security import create_access_token
from app.modules.users.models import AuthSession, User


def bearer_credentials(token):
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


def create_session(db_session, user, expires_at=None):
    auth_session = AuthSession(
        user_id=user.id,
        expires_at=expires_at or datetime.now(UTC) + timedelta(days=30),
    )
    db_session.add(auth_session)
    db_session.commit()
    return auth_session


def resolve_user(dependency, token, db_session):
    """Run the two dependency steps the way FastAPI chains them."""
    credentials = None if token is None else bearer_credentials(token)
    if dependency is get_current_user:
        auth_session = get_current_auth_session(credentials, db_session)
    else:
        auth_session = get_optional_auth_session(credentials, db_session)
    return dependency(auth_session, db_session)


def create_session_token(db_session, user):
    auth_session = create_session(db_session, user)
    return create_access_token(str(user.id), str(auth_session.id))


def test_optional_current_user_returns_none_without_credentials(db_session):
    assert resolve_user(get_optional_current_user, None, db_session) is None


def test_optional_current_user_returns_active_user(db_session):
    user = User(
        full_name="Active User",
        phone_number="+251912345680",
        password_hash="test-hash",
    )
    db_session.add(user)
    db_session.commit()

    token = create_session_token(db_session, user)

    assert resolve_user(get_optional_current_user, token, db_session) is user


def test_current_user_returns_active_user_with_valid_credentials(db_session):
    user = User(
        full_name="Authenticated User",
        phone_number="+251912345682",
        password_hash="test-hash",
    )
    db_session.add(user)
    db_session.commit()

    token = create_session_token(db_session, user)

    assert resolve_user(get_current_user, token, db_session) is user


@pytest.mark.parametrize(
    "token",
    [
        "malformed-token",
        jwt.encode(
            {
                "sub": str(uuid4()),
                "sid": str(uuid4()),
                "exp": datetime.now(UTC) - timedelta(minutes=1),
            },
            settings.JWT_SECRET_KEY.get_secret_value(),
            algorithm=settings.JWT_ALGORITHM,
        ),
        jwt.encode(
            {
                "sub": str(uuid4()),
                "sid": str(uuid4()),
                "exp": datetime.now(UTC) + timedelta(minutes=30),
            },
            "wrong-secret-" + "x" * 32,
            algorithm=settings.JWT_ALGORITHM,
        ),
        create_access_token("not-a-uuid", str(uuid4())),
        create_access_token(str(uuid4()), str(uuid4())),
    ],
    ids=[
        "malformed",
        "expired",
        "invalid-signature",
        "invalid-subject",
        "unknown-session",
    ],
)
def test_optional_current_user_rejects_invalid_tokens(db_session, token):
    with pytest.raises(HTTPException) as exc_info:
        resolve_user(get_optional_current_user, token, db_session)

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

    token = create_session_token(db_session, user)

    with pytest.raises(HTTPException) as exc_info:
        resolve_user(get_optional_current_user, token, db_session)

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Invalid or expired authentication token."
    assert exc_info.value.headers == {"WWW-Authenticate": "Bearer"}


def test_optional_current_user_rejects_revoked_session(db_session):
    user = User(
        full_name="Revoked Session User",
        phone_number="+251912345683",
        password_hash="test-hash",
    )
    db_session.add(user)
    db_session.commit()

    auth_session = create_session(db_session, user)
    auth_session.revoked_at = datetime.now(UTC)
    db_session.commit()

    token = create_access_token(str(user.id), str(auth_session.id))

    with pytest.raises(HTTPException) as exc_info:
        resolve_user(get_optional_current_user, token, db_session)

    assert exc_info.value.status_code == 401


def test_optional_current_user_rejects_expired_session(db_session):
    user = User(
        full_name="Expired Session User",
        phone_number="+251912345684",
        password_hash="test-hash",
    )
    db_session.add(user)
    db_session.commit()

    auth_session = create_session(
        db_session,
        user,
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    token = create_access_token(str(user.id), str(auth_session.id))

    with pytest.raises(HTTPException) as exc_info:
        resolve_user(get_optional_current_user, token, db_session)

    assert exc_info.value.status_code == 401


def test_current_user_still_rejects_missing_credentials(db_session):
    with pytest.raises(HTTPException) as exc_info:
        resolve_user(get_current_user, None, db_session)

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Invalid or expired authentication token."
    assert exc_info.value.headers == {"WWW-Authenticate": "Bearer"}


def make_user_with_session(db_session, *, is_admin, verified_at=None):
    user = User(
        full_name="Someone",
        phone_number="+251912345678",
        password_hash="test-hash",
        is_admin=is_admin,
    )
    db_session.add(user)
    db_session.commit()
    auth_session = create_session(db_session, user)
    auth_session.admin_mfa_verified_at = verified_at
    db_session.commit()
    return user, auth_session


def assert_admin_refused(user, auth_session, detail):
    with pytest.raises(HTTPException) as exc_info:
        get_current_admin(user, auth_session)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == detail
    assert not has_admin_access(user, auth_session)


MFA_REQUIRED = "Administrator MFA verification is required."


@pytest.mark.parametrize(
    "age",
    [timedelta(0), ADMIN_MFA_MAX_AGE - timedelta(minutes=1)],
)
def test_admin_with_recent_mfa_is_allowed(db_session, age):
    admin, auth_session = make_user_with_session(
        db_session, is_admin=True, verified_at=datetime.now(UTC) - age
    )

    assert get_current_admin(admin, auth_session) is admin


@pytest.mark.parametrize(
    "offset",
    [
        None,
        -(ADMIN_MFA_MAX_AGE + timedelta(seconds=1)),
        timedelta(minutes=1),
    ],
    ids=["never", "expired", "future"],
)
def test_admin_without_valid_mfa_is_refused(db_session, offset):
    verified_at = None if offset is None else datetime.now(UTC) + offset
    admin, auth_session = make_user_with_session(
        db_session, is_admin=True, verified_at=verified_at
    )

    assert_admin_refused(admin, auth_session, MFA_REQUIRED)


@pytest.mark.parametrize(
    ("age", "allowed"),
    [(timedelta(hours=1), True), (timedelta(hours=13), False)],
)
def test_naive_mfa_timestamps_are_read_as_utc(db_session, age, allowed):
    admin, auth_session = make_user_with_session(db_session, is_admin=True)
    auth_session.admin_mfa_verified_at = datetime.now(UTC).replace(tzinfo=None) - age

    assert has_admin_access(admin, auth_session) is allowed


def test_another_users_session_grants_nothing(db_session):
    admin, auth_session = make_user_with_session(
        db_session, is_admin=True, verified_at=datetime.now(UTC)
    )
    auth_session.user_id = uuid4()

    assert not has_admin_access(admin, auth_session)


def test_regular_user_is_forbidden(db_session):
    user, auth_session = make_user_with_session(
        db_session, is_admin=False, verified_at=datetime.now(UTC)
    )

    assert_admin_refused(user, auth_session, "Administrator privileges required.")
