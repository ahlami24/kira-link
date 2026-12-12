import pytest

from app.core.security import decode_access_token, verify_password
from app.modules.users.schemas import UserLogin, UserProfileUpdate, UserRegister
from app.modules.users.service import (
    DuplicateEmailError,
    DuplicateUserError,
    EmptyProfileUpdateError,
    InvalidCredentialsError,
    login_user,
    register_user,
    update_user_profile,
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


def test_update_user_full_name(db_session):
    registration_data = UserRegister(
        full_name="Old Name",
        phone_number="0912345678",
        password="securepass123",
    )
    user = register_user(db_session, registration_data)

    update_data = UserProfileUpdate(full_name="New Name")

    updated_user = update_user_profile(db_session, user, update_data)

    assert updated_user.full_name == "New Name"
    assert updated_user.phone_number == "+251912345678"


def test_update_user_email(db_session):
    registration_data = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        password="securepass123",
    )
    user = register_user(db_session, registration_data)

    update_data = UserProfileUpdate(email="NEW@EXAMPLE.COM")

    updated_user = update_user_profile(db_session, user, update_data)

    assert updated_user.email == "new@example.com"
    assert updated_user.full_name == "Abdulaziz Abdurahman"


def test_update_user_full_name_and_email(db_session):
    registration_data = UserRegister(
        full_name="Old Name",
        phone_number="0912345678",
        password="securepass123",
    )
    user = register_user(db_session, registration_data)

    update_data = UserProfileUpdate(
        full_name="New Name",
        email="new@example.com",
    )

    updated_user = update_user_profile(db_session, user, update_data)

    assert updated_user.full_name == "New Name"
    assert updated_user.email == "new@example.com"


def test_update_user_can_clear_email(db_session):
    registration_data = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        email="old@example.com",
        password="securepass123",
    )
    user = register_user(db_session, registration_data)

    update_data = UserProfileUpdate(email=None)

    updated_user = update_user_profile(db_session, user, update_data)

    assert updated_user.email is None


def test_reject_duplicate_profile_email(db_session):
    first_user = register_user(
        db_session,
        UserRegister(
            full_name="First User",
            phone_number="0912345678",
            email="first@example.com",
            password="securepass123",
        ),
    )
    register_user(
        db_session,
        UserRegister(
            full_name="Second User",
            phone_number="0912345679",
            email="second@example.com",
            password="securepass123",
        ),
    )

    update_data = UserProfileUpdate(email="second@example.com")

    with pytest.raises(DuplicateEmailError):
        update_user_profile(db_session, first_user, update_data)

    assert first_user.email == "first@example.com"


def test_reject_empty_profile_update(db_session):
    user = register_user(
        db_session,
        UserRegister(
            full_name="Abdulaziz Abdurahman",
            phone_number="0912345678",
            password="securepass123",
        ),
    )

    update_data = UserProfileUpdate()

    with pytest.raises(EmptyProfileUpdateError):
        update_user_profile(db_session, user, update_data)
