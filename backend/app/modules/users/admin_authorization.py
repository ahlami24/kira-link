"""The administrator authorization rules, and their transactional recheck.

Imports only user models, so dependencies and services can both use it.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.users.models import AuthSession, User

# How long one TOTP verification grants administrator rights.
ADMIN_MFA_MAX_AGE = timedelta(hours=12)


class AdminSessionInvalidError(Exception):
    """The session or account can no longer authenticate."""


class AdminRoleRequiredError(Exception):
    pass


class AdminMfaRequiredError(Exception):
    pass


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def has_valid_admin_mfa(auth_session: AuthSession) -> bool:
    """Whether this session passed MFA recently enough for admin rights."""
    verified_at = auth_session.admin_mfa_verified_at

    if verified_at is None:
        return False

    age = datetime.now(UTC) - _as_utc(verified_at)
    return timedelta(0) <= age <= ADMIN_MFA_MAX_AGE


def has_admin_access(user: User, auth_session: AuthSession | None) -> bool:
    """The one rule for administrator rights over HTTP."""
    return (
        auth_session is not None
        and auth_session.user_id == user.id
        and user.is_active
        and user.is_admin
        and has_valid_admin_mfa(auth_session)
    )


def lock_admin(db: Session, *, user_id: uuid.UUID, session_id: uuid.UUID) -> User:
    """Recheck administrator access and hold it until the transaction ends.

    Locks the user, then the session, FOR NO KEY UPDATE: revocation, suspension,
    demotion and resets wait, while other transactions can still reference the
    user through a foreign key. The caller must mutate and commit using `db`.
    """
    user = db.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    if user is None or not user.is_active:
        raise AdminSessionInvalidError
    if not user.is_admin:
        raise AdminRoleRequiredError

    auth_session = db.scalar(
        select(AuthSession)
        .where(AuthSession.id == session_id, AuthSession.user_id == user_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    if (
        auth_session is None
        or auth_session.revoked_at is not None
        or _as_utc(auth_session.expires_at) <= datetime.now(UTC)
    ):
        raise AdminSessionInvalidError
    if not has_admin_access(user, auth_session):
        raise AdminMfaRequiredError

    return user
