import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import (
    create_access_token,
    create_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.modules.users.models import AccountStatusAudit, AuthSession, RefreshToken, User
from app.modules.users.schemas import (
    UserLogin,
    UserProfileUpdate,
    UserRegister,
)

DUMMY_PASSWORD_HASH = hash_password(secrets.token_urlsafe(32))


# PostgreSQL advisory lock key for account status changes (ASCII "KLAS").
# Advisory keys are shared by the whole database: do not reuse this value.
ACCOUNT_STATUS_ADVISORY_LOCK_KEY = 0x4B4C4153


class DuplicateUserError(Exception):
    pass


class DuplicateEmailError(Exception):
    pass


class EmptyProfileUpdateError(Exception):
    pass


class InvalidCredentialsError(Exception):
    pass


class InvalidRefreshTokenError(Exception):
    pass


class AccountNotFoundError(Exception):
    pass


class AdminAuthorizationError(Exception):
    pass


class InvalidAccountStatusTransitionError(Exception):
    pass


class AccountProtectionError(InvalidAccountStatusTransitionError):
    """The change would lock out an administrator."""


def register_user(db: Session, user_data: UserRegister) -> User:
    conditions = [User.phone_number == user_data.phone_number]

    if user_data.email is not None:
        conditions.append(User.email == user_data.email)

    existing_user = db.scalar(select(User).where(or_(*conditions)))

    if existing_user:
        raise DuplicateUserError("Phone number or email is already registered.")

    user = User(
        full_name=user_data.full_name,
        phone_number=user_data.phone_number,
        email=user_data.email,
        password_hash=hash_password(user_data.password),
    )

    db.add(user)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DuplicateUserError(
            "Phone number or email is already registered."
        ) from exc

    db.refresh(user)

    return user


def login_user(db: Session, user_data: UserLogin) -> dict[str, str]:
    user = db.scalar(select(User).where(User.phone_number == user_data.phone_number))

    if user is None:
        verify_password(user_data.password, DUMMY_PASSWORD_HASH)
        raise InvalidCredentialsError("Incorrect phone number or password.")

    password_valid = verify_password(user_data.password, user.password_hash)

    if not password_valid:
        raise InvalidCredentialsError("Incorrect phone number or password.")

    # Re-read the status under a row lock held until the session is committed.
    # An account status change either completes first and is seen here, or
    # waits and then revokes the session created below. The password is
    # verified above so that the lock is not held during hashing.
    user = db.scalar(
        select(User)
        .where(User.id == user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if user is None or not user.is_active:
        db.rollback()
        raise InvalidCredentialsError("Incorrect phone number or password.")

    now = datetime.now(UTC)
    session_expires_at = now + timedelta(days=settings.AUTH_SESSION_EXPIRE_DAYS)

    auth_session = AuthSession(
        user_id=user.id,
        expires_at=session_expires_at,
    )

    refresh_token = create_refresh_token()

    db.add(auth_session)
    db.flush()

    db.add(
        RefreshToken(
            session_id=auth_session.id,
            token_hash=hash_refresh_token(refresh_token),
            expires_at=session_expires_at,
        )
    )

    access_token = create_access_token(
        user_id=str(user.id),
        session_id=str(auth_session.id),
    )

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
    }


def refresh_access_tokens(
    db: Session,
    raw_refresh_token: str,
) -> dict[str, str]:
    now = datetime.now(UTC)
    token_hash = hash_refresh_token(raw_refresh_token)

    # Unlocked lookups identify the user whose row must be locked first.
    initial_token = db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    )

    if initial_token is None:
        raise InvalidRefreshTokenError("Invalid or expired refresh token.")

    initial_session = db.scalar(
        select(AuthSession).where(AuthSession.id == initial_token.session_id)
    )

    if initial_session is None:
        raise InvalidRefreshTokenError("Invalid or expired refresh token.")

    # Consistent lock order: User -> RefreshToken -> AuthSession.
    # populate_existing replaces the values cached by the unlocked lookups
    # with the state committed while this request waited for the locks.
    user = db.scalar(
        select(User)
        .where(User.id == initial_session.user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if user is None or user.status != "active":
        raise InvalidRefreshTokenError("Invalid or expired refresh token.")

    refresh_token = db.scalar(
        select(RefreshToken)
        .where(
            RefreshToken.token_hash == token_hash,
            RefreshToken.session_id == initial_session.id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if refresh_token is None:
        raise InvalidRefreshTokenError("Invalid or expired refresh token.")

    auth_session = db.scalar(
        select(AuthSession)
        .where(
            AuthSession.id == refresh_token.session_id,
            AuthSession.user_id == user.id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if auth_session is None:
        raise InvalidRefreshTokenError("Invalid or expired refresh token.")

    if refresh_token.used_at is not None:
        auth_session.revoked_at = now
        auth_session.revoke_reason = "refresh_token_reuse"

        db.execute(
            RefreshToken.__table__.update()
            .where(RefreshToken.session_id == auth_session.id)
            .values(revoked_at=now)
        )
        db.commit()

        raise InvalidRefreshTokenError("Refresh token reuse detected.")

    if refresh_token.revoked_at is not None:
        raise InvalidRefreshTokenError("Invalid or expired refresh token.")

    session_expiry = auth_session.expires_at
    token_expiry = refresh_token.expires_at

    # SQLite may return naive datetimes for timezone-aware columns.
    if session_expiry.tzinfo is None:
        session_expiry = session_expiry.replace(tzinfo=UTC)
    if token_expiry.tzinfo is None:
        token_expiry = token_expiry.replace(tzinfo=UTC)

    if (
        auth_session.revoked_at is not None
        or session_expiry <= now
        or token_expiry <= now
    ):
        raise InvalidRefreshTokenError("Invalid or expired refresh token.")

    new_raw_token = create_refresh_token()

    refresh_token.used_at = now
    auth_session.last_used_at = now

    db.add(
        RefreshToken(
            session_id=auth_session.id,
            token_hash=hash_refresh_token(new_raw_token),
            expires_at=auth_session.expires_at,
        )
    )

    access_token = create_access_token(
        user_id=str(user.id),
        session_id=str(auth_session.id),
    )

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "access_token": access_token,
        "refresh_token": new_raw_token,
    }


def update_user_profile(
    db: Session,
    user: User,
    user_data: UserProfileUpdate,
) -> User:
    updates = user_data.model_dump(exclude_unset=True)

    if not updates:
        raise EmptyProfileUpdateError("No profile fields provided.")

    if "email" in updates and updates["email"] is not None:
        existing_user = db.scalar(
            select(User).where(
                User.email == updates["email"],
                User.id != user.id,
            )
        )

        if existing_user:
            raise DuplicateEmailError("Email is already registered.")

    for field, value in updates.items():
        setattr(user, field, value)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        original_error = exc.orig
        constraint_name = getattr(
            getattr(original_error, "diag", None), "constraint_name", None
        )
        if constraint_name == "uq_users_email":
            raise DuplicateEmailError("Email is already registered.") from exc
        raise

    db.refresh(user)

    return user


def change_account_status(
    db: Session,
    *,
    target_user_id,
    actor: User,
    new_status: str,
    reason: str,
) -> User:
    """Change an account's lifecycle status and record the action atomically."""
    allowed_transitions = {
        "active": {"suspended", "deleted"},
        "suspended": {"active", "deleted"},
        "deleted": set(),
    }

    normalized_reason = reason.strip()

    if not normalized_reason or len(normalized_reason) > 500:
        raise InvalidAccountStatusTransitionError(
            "Reason must contain between 1 and 500 characters."
        )

    if new_status not in allowed_transitions:
        raise InvalidAccountStatusTransitionError(
            "Requested account status is invalid."
        )

    try:
        # Serialize status changes so that two administrators cannot act on
        # each other at once. Released automatically at commit or rollback.
        # Other databases (SQLite in unit tests) have no advisory locks.
        if db.get_bind().dialect.name == "postgresql":
            db.execute(
                select(func.pg_advisory_xact_lock(ACCOUNT_STATUS_ADVISORY_LOCK_KEY))
            )

        # Lock the actor and target in UUID order and replace any cached state.
        locked_users = {
            user.id: user
            for user in db.scalars(
                select(User)
                .where(User.id.in_([actor.id, target_user_id]))
                .order_by(User.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        }

        authorized_actor = locked_users.get(actor.id)

        if (
            authorized_actor is None
            or not authorized_actor.is_admin
            or authorized_actor.status != "active"
        ):
            raise AdminAuthorizationError("An active administrator is required.")

        target = locked_users.get(target_user_id)

        if target is None:
            raise AccountNotFoundError("Account not found.")

        previous_status = target.status

        if new_status not in allowed_transitions[previous_status]:
            raise InvalidAccountStatusTransitionError(
                f"Cannot change account status from "
                f"'{previous_status}' to '{new_status}'."
            )

        if new_status in {"suspended", "deleted"}:
            if target.is_admin and previous_status == "active":
                active_admins = db.scalar(
                    select(func.count())
                    .select_from(User)
                    .where(User.is_admin.is_(True), User.status == "active")
                )
                if active_admins <= 1:
                    raise AccountProtectionError(
                        "The last active administrator cannot be suspended or deleted."
                    )

            if target.id == authorized_actor.id:
                raise AccountProtectionError(
                    "You cannot suspend or delete your own account."
                )

        now = datetime.now(UTC)

        target.status = new_status

        db.add(
            AccountStatusAudit(
                target_user_id=target.id,
                actor_user_id=authorized_actor.id,
                previous_status=previous_status,
                new_status=new_status,
                reason=normalized_reason,
            )
        )

        if new_status in {"suspended", "deleted"}:
            revoke_reason = (
                "account_suspended" if new_status == "suspended" else "account_deleted"
            )

            # Follow the refresh operation's lock order:
            # User (already locked) -> RefreshToken -> AuthSession.
            db.scalars(
                select(RefreshToken)
                .join(AuthSession, RefreshToken.session_id == AuthSession.id)
                .where(AuthSession.user_id == target.id)
                .order_by(RefreshToken.id)
                .with_for_update(of=RefreshToken)
            ).all()

            db.scalars(
                select(AuthSession)
                .where(AuthSession.user_id == target.id)
                .order_by(AuthSession.id)
                .with_for_update()
            ).all()

            db.execute(
                update(RefreshToken)
                .where(
                    RefreshToken.session_id.in_(
                        select(AuthSession.id).where(AuthSession.user_id == target.id)
                    ),
                    RefreshToken.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )

            db.execute(
                update(AuthSession)
                .where(
                    AuthSession.user_id == target.id,
                    AuthSession.revoked_at.is_(None),
                )
                .values(
                    revoked_at=now,
                    revoke_reason=revoke_reason,
                )
            )

        db.commit()
        db.refresh(target)

        return target

    except Exception:
        db.rollback()
        raise
