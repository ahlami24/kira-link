import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select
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
from app.modules.users.models import AuthSession, RefreshToken, User
from app.modules.users.schemas import (
    UserLogin,
    UserProfileUpdate,
    UserRegister,
)

DUMMY_PASSWORD_HASH = hash_password(secrets.token_urlsafe(32))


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

    if not user.is_active or not password_valid:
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

    refresh_token = db.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_hash == token_hash)
        .with_for_update()
    )

    if refresh_token is None:
        raise InvalidRefreshTokenError("Invalid or expired refresh token.")

    auth_session = db.scalar(
        select(AuthSession)
        .where(AuthSession.id == refresh_token.session_id)
        .with_for_update()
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

    user = db.scalar(
        select(User).where(
            User.id == auth_session.user_id,
            User.is_active.is_(True),
        )
    )

    if user is None:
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
