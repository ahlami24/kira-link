from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.security import decode_access_token
from app.modules.users.admin_authorization import ADMIN_MFA_MAX_AGE as ADMIN_MFA_MAX_AGE
from app.modules.users.admin_authorization import (
    AdminMfaRequiredError,
    AdminRoleRequiredError,
    AdminSessionInvalidError,
    has_admin_access,
    lock_admin,
)
from app.modules.users.models import AuthSession, User
from app.shared.storage.base import StorageBackend
from app.shared.storage.factory import create_storage_backend

bearer_scheme = HTTPBearer(auto_error=False)


def get_storage_backend() -> StorageBackend:
    return create_storage_backend(settings)


def _get_auth_session_from_credentials(
    credentials: HTTPAuthorizationCredentials | None,
    db: Session,
) -> AuthSession:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired authentication token.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if credentials is None:
        raise unauthorized

    try:
        payload = decode_access_token(credentials.credentials)
        user_id = UUID(payload["sub"])
        session_id = UUID(payload["sid"])
    except (jwt.InvalidTokenError, ValueError, TypeError, KeyError):
        raise unauthorized from None

    auth_session = db.scalar(
        select(AuthSession).where(
            AuthSession.id == session_id,
            AuthSession.user_id == user_id,
            AuthSession.revoked_at.is_(None),
        )
    )

    if auth_session is None:
        raise unauthorized

    now = datetime.now(UTC)
    session_expiry = auth_session.expires_at

    if session_expiry.tzinfo is None:
        session_expiry = session_expiry.replace(tzinfo=UTC)

    if session_expiry <= now:
        raise unauthorized

    user = db.scalar(
        select(User).where(
            User.id == user_id,
            User.status == "active",
        )
    )

    if user is None:
        raise unauthorized

    return auth_session


def get_current_auth_session(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(bearer_scheme),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> AuthSession:
    return _get_auth_session_from_credentials(credentials, db)


def _active_user(db: Session, auth_session: AuthSession) -> User:
    user = db.scalar(
        select(User).where(
            User.id == auth_session.user_id,
            User.status == "active",
        )
    )

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user


def get_current_user(
    auth_session: Annotated[AuthSession, Depends(get_current_auth_session)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    return _active_user(db, auth_session)


def get_optional_auth_session(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(bearer_scheme),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> AuthSession | None:
    """None for anonymous requests. Bad credentials are still rejected."""
    if credentials is None:
        return None

    return _get_auth_session_from_credentials(credentials, db)


def get_optional_current_user(
    auth_session: Annotated[AuthSession | None, Depends(get_optional_auth_session)],
    db: Annotated[Session, Depends(get_db)],
) -> User | None:
    if auth_session is None:
        return None

    return _active_user(db, auth_session)


ADMIN_ROLE_REQUIRED = "Administrator privileges required."
ADMIN_MFA_REQUIRED = "Administrator MFA verification is required."


def get_current_admin(
    current_user: Annotated[User, Depends(get_current_user)],
    auth_session: Annotated[AuthSession, Depends(get_current_auth_session)],
) -> User:
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ADMIN_ROLE_REQUIRED,
        )

    if not has_admin_access(current_user, auth_session):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ADMIN_MFA_REQUIRED,
        )

    return current_user


# Calling it locks and rechecks the administrator; returns the fresh user.
AdminAuthorizer = Callable[[], User]


def get_current_admin_for_mutation(
    current_admin: Annotated[User, Depends(get_current_admin)],
    auth_session: Annotated[AuthSession, Depends(get_current_auth_session)],
    db: Annotated[Session, Depends(get_db)],
) -> AdminAuthorizer:
    """For every route that changes data as an administrator.

    The route must call the result as its first statement. The lock is not taken
    here because FastAPI can run a dependency and its route on different threads:
    a lock holder waiting for a thread, while other requests occupy every thread
    waiting for its lock, stalls the server. `db` is the request's session, so
    the locks last until the service commits.
    """
    user_id, session_id = current_admin.id, auth_session.id

    def authorize() -> User:
        try:
            return lock_admin(db, user_id=user_id, session_id=session_id)
        except AdminSessionInvalidError:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired authentication token.",
                headers={"WWW-Authenticate": "Bearer"},
            ) from None
        except AdminRoleRequiredError:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail=ADMIN_ROLE_REQUIRED
            ) from None
        except AdminMfaRequiredError:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail=ADMIN_MFA_REQUIRED
            ) from None

    return authorize
