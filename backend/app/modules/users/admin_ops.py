"""Operator actions on administrator accounts. Each function is one transaction.

These are reachable only from the command line (app/cli.py). The operator name
is an audit label: access to the server and database is the real control.

Lock order: User -> RefreshToken -> AuthSession -> enrollment grant.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.modules.users.mfa_service import (
    clear_pending_totp,
    issue_grant,
    revoke_live_grants,
)
from app.modules.users.models import AuthSession, RefreshToken, User
from app.modules.users.schemas import UserRegister
from app.modules.users.security_audit import add_audit_event

MAXIMUM_OPERATOR_LENGTH = 100


class AdminOperationError(Exception):
    """The operation was refused. The message is safe to show."""


def _actor(operator: str) -> str:
    name = operator.strip()
    if not name or len(name) > MAXIMUM_OPERATOR_LENGTH or not name.isprintable():
        raise AdminOperationError(
            "Operator name must be 1 to 100 printable characters."
        )
    return f"operator:{name}"


@contextmanager
def _transaction(db: Session) -> Iterator[None]:
    try:
        yield
        db.commit()
    except Exception:
        db.rollback()
        raise


def _lock_admin(db: Session, phone_number: str) -> User:
    user = db.scalar(
        select(User)
        .where(User.phone_number == phone_number)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is None or not user.is_admin:
        raise AdminOperationError("No administrator has that phone number.")
    if user.status == "deleted":
        raise AdminOperationError("That account is deleted.")
    return user


def _revoke_access(db: Session, user: User, *, reason: str) -> None:
    """Revoke refresh tokens, then sessions, then live enrollment grants."""
    now = datetime.now(UTC)
    session_ids = select(AuthSession.id).where(AuthSession.user_id == user.id)

    db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.session_id.in_(session_ids),
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    db.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now, revoke_reason=reason)
    )
    revoke_live_grants(db, user.id, now=now)


def create_admin(db: Session, *, admin_data: UserRegister, operator: str) -> User:
    """Create a new administrator. An existing account is never promoted."""
    actor = _actor(operator)
    exists = "An account with that phone number or email already exists."

    try:
        with _transaction(db):
            if db.scalar(
                select(User.id).where(User.phone_number == admin_data.phone_number)
            ):
                raise AdminOperationError(exists)

            user = User(
                full_name=admin_data.full_name,
                phone_number=admin_data.phone_number,
                email=admin_data.email,
                password_hash=hash_password(admin_data.password),
                is_admin=True,
            )
            db.add(user)
            db.flush()
            add_audit_event(db, action="admin_created", target_id=user.id, actor=actor)
    except IntegrityError:
        # Another creation won the race. No chaining: it holds the parameters.
        raise AdminOperationError(exists) from None

    return user


def issue_enrollment_grant(db: Session, *, phone_number: str, operator: str) -> str:
    actor = _actor(operator)

    with _transaction(db):
        user = _lock_admin(db, phone_number)
        if user.status != "active":
            raise AdminOperationError("That account is not active.")
        if user.totp_secret_encrypted is not None:
            raise AdminOperationError(
                "MFA is already enrolled. Use reset-admin-mfa to replace it."
            )

        token = issue_grant(db, user, operator=actor)
        add_audit_event(
            db, action="enrollment_grant_issued", target_id=user.id, actor=actor
        )

    return token


def reset_admin_mfa(db: Session, *, phone_number: str, operator: str) -> str | None:
    """Remove MFA and all access. Returns a new grant for an active account.

    Works without TOTP_ENCRYPTION_KEY, so it can recover from a lost key.
    A suspended account gets no grant.
    """
    actor = _actor(operator)

    with _transaction(db):
        user = _lock_admin(db, phone_number)
        _revoke_access(db, user, reason="mfa_reset")

        user.totp_secret_encrypted = None
        user.totp_enabled_at = None
        user.totp_last_counter = None
        clear_pending_totp(user)
        add_audit_event(db, action="mfa_reset", target_id=user.id, actor=actor)

        token = None
        if user.status == "active":
            token = issue_grant(db, user, operator=actor)
            add_audit_event(
                db, action="enrollment_grant_issued", target_id=user.id, actor=actor
            )

    return token


def reset_admin_password(
    db: Session, *, phone_number: str, new_password: str, operator: str
) -> None:
    """Change the password and revoke all access. Active MFA is kept."""
    actor = _actor(operator)
    if not 8 <= len(new_password) <= 128:
        raise AdminOperationError("Password must be 8 to 128 characters.")

    # Hash before locking so the user row is not held during Argon2.
    password_hash = hash_password(new_password)

    with _transaction(db):
        user = _lock_admin(db, phone_number)
        user.password_hash = password_hash
        clear_pending_totp(user)
        _revoke_access(db, user, reason="password_reset")
        add_audit_event(db, action="password_reset", target_id=user.id, actor=actor)
