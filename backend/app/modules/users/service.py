import secrets

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import (
    create_access_token,
    hash_password,
    verify_password,
)
from app.modules.users.models import User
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


def login_user(db: Session, user_data: UserLogin) -> str:
    user = db.scalar(select(User).where(User.phone_number == user_data.phone_number))

    if user is None:
        verify_password(user_data.password, DUMMY_PASSWORD_HASH)
        raise InvalidCredentialsError("Incorrect phone number or password.")

    password_valid = verify_password(user_data.password, user.password_hash)

    if not user.is_active or not password_valid:
        raise InvalidCredentialsError("Incorrect phone number or password.")

    return create_access_token(str(user.id))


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
