import pytest

from app.core.security import decode_access_token, verify_password
from app.modules.users.schemas import UserLogin, UserRegister
from app.modules.users.service import (
    DuplicateUserError,
    InvalidCredentialsError,
    login_user,
    register_user,
)


def test_register_user_successfully(db_session):
    user_data = UserRegister(
        full_name="Abdulaziz Abdurahman",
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
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        password="securepass123",
    )

    second_user = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="+251912345678",
        password="anotherpass123",
    )

    register_user(db_session, first_user)

    with pytest.raises(DuplicateUserError):
        register_user(db_session, second_user)


def test_reject_duplicate_email(db_session):
    first_user = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        email="user@example.com",
        password="securepass123",
    )

    second_user = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345679",
        email="user@example.com",
        password="anotherpass123",
    )

    register_user(db_session, first_user)

    with pytest.raises(DuplicateUserError):
        register_user(db_session, second_user)


def test_register_multiple_users_without_email(db_session):
    first_user = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        password="securepass123",
    )

    second_user = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345679",
        password="anotherpass123",
    )

    first_registered = register_user(db_session, first_user)
    second_registered = register_user(db_session, second_user)

    assert first_registered.email is None
    assert second_registered.email is None
    assert first_registered.id != second_registered.id


def test_login_user_successfully(db_session):
    registration_data = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        password="securepass123",
    )
    register_user(db_session, registration_data)

    login_data = UserLogin(
        phone_number="+251912345678",
        password="securepass123",
    )

    token = login_user(db_session, login_data)
    payload = decode_access_token(token)

    assert payload["sub"] is not None
    assert "exp" in payload


def test_reject_login_with_incorrect_password(db_session):
    registration_data = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        password="securepass123",
    )
    register_user(db_session, registration_data)

    login_data = UserLogin(
        phone_number="0912345678",
        password="wrongpassword",
    )

    with pytest.raises(InvalidCredentialsError) as exc:
        login_user(db_session, login_data)

    assert str(exc.value) == "Incorrect phone number or password."


def test_reject_login_with_unknown_phone_number(db_session):
    login_data = UserLogin(
        phone_number="0912345678",
        password="securepass123",
    )

    with pytest.raises(InvalidCredentialsError) as exc:
        login_user(db_session, login_data)

    assert str(exc.value) == "Incorrect phone number or password."


def test_reject_login_for_inactive_user(db_session):
    registration_data = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        password="securepass123",
    )
    user = register_user(db_session, registration_data)

    user.is_active = False
    db_session.commit()

    login_data = UserLogin(
        phone_number="0912345678",
        password="securepass123",
    )

    with pytest.raises(InvalidCredentialsError):
        login_user(db_session, login_data)
