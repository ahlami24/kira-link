"""Administrator enrollment grants, enrollment and TOTP verification.

Only a SHA-256 hash of a grant is stored; the token has 256 random bits, so a
fast hash is sufficient.

Lock order: User -> RefreshToken -> AuthSession -> enrollment grant. Every
locked read uses populate_existing, because the request has already loaded the
user and session while authenticating.
"""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.secrets_check import SecurityConfigurationError
from app.core.security import (
    create_access_token,
    create_refresh_token,
    hash_refresh_token,
    verify_password,
)
from app.modules.users.models import (
    AdminEnrollmentGrant,
    AuthSession,
    RefreshToken,
    User,
)
from app.modules.users.rate_limit import (
    RateLimitedError,
    add_totp_attempt,
    check_totp_limit,
    record_outcome,
    reserve_password_attempt,
)
from app.modules.users.security_audit import add_audit_event
from app.modules.users.totp import (
    TOTPConfigurationError,
    build_totp_provisioning_uri,
    decrypt_totp_secret,
    encrypt_totp_secret,
    generate_totp_secret,
    verify_totp_code,
)

GRANT_LIFETIME = timedelta(minutes=15)


def hash_grant_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def revoke_live_grants(db: Session, user_id: uuid.UUID, *, now: datetime) -> None:
    db.execute(
        update(AdminEnrollmentGrant)
        .where(
            AdminEnrollmentGrant.user_id == user_id,
            AdminEnrollmentGrant.consumed_at.is_(None),
            AdminEnrollmentGrant.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )


def clear_pending_totp(user: User) -> None:
    user.totp_pending_secret_encrypted = None
    user.totp_pending_secret_created_at = None


def issue_grant(db: Session, user: User, *, operator: str) -> str:
    """Replace any live grant and return the new raw token, this once.

    `user` must be locked by the caller and already checked for eligibility.
    """
    now = datetime.now(UTC)
    token = secrets.token_urlsafe(32)

    revoke_live_grants(db, user.id, now=now)
    clear_pending_totp(user)
    db.add(
        AdminEnrollmentGrant(
            user_id=user.id,
            token_hash=hash_grant_token(token),
            issued_at=now,
            expires_at=now + GRANT_LIFETIME,
            operator_identifier=operator,
        )
    )
    return token


class MfaSessionError(Exception):
    """The calling session is no longer usable."""


class MfaDeniedError(Exception):
    """The request is not allowed. The message does not say which check failed."""


class InvalidTotpCodeError(Exception):
    def __init__(self):
        super().__init__("Invalid authentication code.")


ENROLLMENT_DENIED = "Enrollment could not be authorized."
VERIFICATION_DENIED = "MFA verification is not available."


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _lock_user(db: Session, user_id: uuid.UUID) -> User:
    user = db.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is None or not user.is_active:
        raise MfaSessionError("Invalid or expired authentication token.")
    return user


def _lock_session(
    db: Session, user: User, session_id: uuid.UUID, now: datetime
) -> AuthSession:
    """Lock the session's refresh tokens, then the session, and recheck it."""
    db.scalars(
        select(RefreshToken)
        .where(RefreshToken.session_id == session_id)
        .order_by(RefreshToken.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    auth_session = db.scalar(
        select(AuthSession)
        .where(AuthSession.id == session_id, AuthSession.user_id == user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        auth_session is None
        or auth_session.revoked_at is not None
        or _as_utc(auth_session.expires_at) <= now
    ):
        raise MfaSessionError("Invalid or expired authentication token.")
    return auth_session


def _lock_usable_grant(
    db: Session, user: User, token: str, now: datetime
) -> AdminEnrollmentGrant | None:
    grant = db.scalar(
        select(AdminEnrollmentGrant)
        .where(
            AdminEnrollmentGrant.user_id == user.id,
            AdminEnrollmentGrant.token_hash == hash_grant_token(token),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        grant is None
        or grant.consumed_at is not None
        or grant.revoked_at is not None
        or _as_utc(grant.expires_at) <= now
    ):
        return None
    return grant


def start_enrollment(
    db: Session,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    password: str,
    grant_token: str,
    source: str | None,
) -> tuple[str, datetime]:
    """Bind a grant to this session and create a pending secret. Commits.

    Returns the provisioning URI, which contains the secret, and the deadline
    for confirming it.
    """
    user = db.scalar(select(User).where(User.id == user_id))
    if user is None or not user.is_admin:
        raise MfaDeniedError("Administrator privileges required.")

    # Committed on its own, like login. Also ends this request's first read.
    attempt_ids = reserve_password_attempt(
        db, phone_number=user.phone_number, source=source
    )
    verified_password_hash = user.password_hash
    # Hash before locking so no row is held during Argon2.
    password_valid = verify_password(password, verified_password_hash)

    try:
        user = _lock_user(db, user_id)
        now = datetime.now(UTC)
        auth_session = _lock_session(db, user, session_id, now)
        grant = _lock_usable_grant(db, user, grant_token, now)

        if (
            not password_valid
            or user.password_hash != verified_password_hash
            or not user.is_admin
            or user.totp_secret_encrypted is not None
            or grant is None
            or grant.started_session_id not in (None, auth_session.id)
        ):
            # One outcome for every reason, so the limiter does not reveal
            # whether the password was right.
            record_outcome(db, attempt_ids, "failure")
            db.commit()
            raise MfaDeniedError(ENROLLMENT_DENIED)

        secret = generate_totp_secret()
        try:
            user.totp_pending_secret_encrypted = encrypt_totp_secret(secret)
        except TOTPConfigurationError as exc:
            raise SecurityConfigurationError(str(exc)) from None
        user.totp_pending_secret_created_at = now
        grant.started_session_id = auth_session.id

        uri = build_totp_provisioning_uri(secret, account_name=user.phone_number)
        expires_at = _as_utc(grant.expires_at)
        add_audit_event(
            db, action="enrollment_started", target_id=user.id, actor=str(user.id)
        )
        record_outcome(db, attempt_ids, "success")
        db.commit()
    except Exception:
        db.rollback()
        raise

    return uri, expires_at


def _accept_code(
    db: Session, user: User, encrypted_secret: str, code: str, now: datetime
) -> int:
    """Return the accepted TOTP counter. The user row must be locked.

    A rejected code is committed before the error is raised.
    """
    check_totp_limit(db, user_id=user.id, now=now)

    try:
        secret = decrypt_totp_secret(encrypted_secret)
    except (TOTPConfigurationError, ValueError):
        # A server fault: not an attempt, and never "not enrolled".
        raise SecurityConfigurationError("TOTP secret is unavailable.") from None

    counter = verify_totp_code(secret, code, timestamp=int(now.timestamp()))
    replayed = (
        counter is not None
        and user.totp_last_counter is not None
        and counter <= user.totp_last_counter
    )
    if counter is not None and not replayed:
        return counter

    actor = str(user.id)
    add_totp_attempt(db, user_id=user.id, outcome="failure", now=now)
    if replayed:
        add_audit_event(
            db, action="totp_replay_rejected", target_id=user.id, actor=actor
        )
    db.flush()
    try:
        check_totp_limit(db, user_id=user.id, now=now)
    except RateLimitedError:
        # Reached by this failure; later requests are refused before this.
        add_audit_event(db, action="mfa_limit_reached", target_id=user.id, actor=actor)
    db.commit()
    raise InvalidTotpCodeError


def _rotate_session(
    db: Session, user: User, old: AuthSession, now: datetime, *, reason: str
) -> dict[str, str]:
    """Replace the locked session with a verified one that expires no later."""
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.session_id == old.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    old.revoked_at = now
    old.revoke_reason = reason

    new = AuthSession(
        user_id=user.id,
        expires_at=old.expires_at,
        admin_mfa_verified_at=now,
    )
    db.add(new)
    db.flush()

    old.replaced_by_session_id = new.id
    db.flush()

    refresh_token = create_refresh_token()
    db.add(
        RefreshToken(
            session_id=new.id,
            token_hash=hash_refresh_token(refresh_token),
            expires_at=old.expires_at,
        )
    )
    return {
        "access_token": create_access_token(
            user_id=str(user.id), session_id=str(new.id)
        ),
        "refresh_token": refresh_token,
    }


def confirm_enrollment(
    db: Session,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    grant_token: str,
    code: str,
) -> dict[str, str]:
    """Activate the pending secret and rotate the session. One transaction."""
    try:
        user = _lock_user(db, user_id)
        now = datetime.now(UTC)
        auth_session = _lock_session(db, user, session_id, now)
        grant = _lock_usable_grant(db, user, grant_token, now)

        if (
            not user.is_admin
            or user.totp_secret_encrypted is not None
            or user.totp_pending_secret_encrypted is None
            or grant is None
            or grant.started_session_id != auth_session.id
        ):
            raise MfaDeniedError(ENROLLMENT_DENIED)

        counter = _accept_code(db, user, user.totp_pending_secret_encrypted, code, now)

        user.totp_secret_encrypted = user.totp_pending_secret_encrypted
        user.totp_enabled_at = now
        user.totp_last_counter = counter
        clear_pending_totp(user)
        grant.consumed_at = now

        tokens = _rotate_session(db, user, auth_session, now, reason="mfa_enrolled")
        add_totp_attempt(db, user_id=user.id, outcome="success", now=now)
        add_audit_event(
            db, action="mfa_enrolled", target_id=user.id, actor=str(user.id)
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return tokens


def verify_totp(
    db: Session, *, user_id: uuid.UUID, session_id: uuid.UUID, code: str
) -> dict[str, str]:
    """Verify an enrolled administrator and rotate the session."""
    try:
        user = _lock_user(db, user_id)
        now = datetime.now(UTC)
        auth_session = _lock_session(db, user, session_id, now)

        if not user.is_admin or user.totp_secret_encrypted is None:
            raise MfaDeniedError(VERIFICATION_DENIED)

        user.totp_last_counter = _accept_code(
            db, user, user.totp_secret_encrypted, code, now
        )
        tokens = _rotate_session(db, user, auth_session, now, reason="mfa_verified")
        add_totp_attempt(db, user_id=user.id, outcome="success", now=now)
        add_audit_event(
            db, action="mfa_verified", target_id=user.id, actor=str(user.id)
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return tokens
