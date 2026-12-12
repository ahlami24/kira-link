from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.modules.users.models import User
from app.modules.users.schemas import UserRegister


class DuplicateUserError(Exception):
    pass


def register_user(db: Session, user_data: UserRegister) -> User:
    existing_user = db.scalar(
        select(User).where(
            or_(
                User.phone_number == user_data.phone_number,
                User.email == user_data.email,
            )
        )
    )

    if existing_user:
        raise DuplicateUserError(
            "Phone number or email is already registered."
        )

    user = User(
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