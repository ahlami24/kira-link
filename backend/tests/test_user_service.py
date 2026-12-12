import pytest

from app.core.security import verify_password
from app.modules.users.schemas import UserRegister
from app.modules.users.service import (
    DuplicateUserError,
    register_user,
)


def test_register_user_successfully(db_session):
    user_data = UserRegister(
        phone_number="0912345678",
        email="user@example.com",
        password="securepass123",
    )

    user = register_user(db_session, user_data)

    assert user.phone_number == "+251912345678"
    assert user.email == "user@example.com"
    assert user.is_active is True
    assert user.is_admin is False
    assert verify_password("securepass123", user.password_hash)


def test_reject_duplicate_phone_number(db_session):
    first_user = UserRegister(
        phone_number="0912345678",
        password="securepass123",
    )

    second_user = UserRegister(
        phone_number="+251912345678",
        password="anotherpass123",
    )

    register_user(db_session, first_user)

    with pytest.raises(DuplicateUserError):
        register_user(db_session, second_user)


def test_reject_duplicate_email(db_session):
    first_user = UserRegister(
        phone_number="0912345678",
        email="user@example.com",
        password="securepass123",
    )

    second_user = UserRegister(
        phone_number="0912345679",
        email="user@example.com",
        password="anotherpass123",
    )

    register_user(db_session, first_user)

    with pytest.raises(DuplicateUserError):
        register_user(db_session, second_user)


def test_register_multiple_users_without_email(db_session):
    first_user = UserRegister(
        phone_number="0912345678",
        password="securepass123",
    )

    second_user = UserRegister(
        phone_number="0912345679",
        password="anotherpass123",
    )

    first_registered = register_user(db_session, first_user)
    second_registered = register_user(db_session, second_user)

    assert first_registered.email is None
    assert second_registered.email is None
    assert first_registered.id != second_registered.id
