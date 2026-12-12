import pytest
from pydantic import ValidationError

from app.modules.users.schemas import UserProfileUpdate, UserRegister


def test_registration_normalizes_phone_number():
    user = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        password="securepass123",
    )

    assert user.phone_number == "+251912345678"


def test_registration_normalizes_email():
    user = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        email="  USER@EXAMPLE.COM ",
        password="securepass123",
    )

    assert user.email == "user@example.com"


def test_email_is_optional():
    user = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        password="securepass123",
    )

    assert user.email is None


def test_rejects_invalid_email():
    with pytest.raises(ValidationError):
        UserRegister(
            full_name="Abdulaziz Abdurahman",
            phone_number="0912345678",
            email="not-an-email",
            password="securepass123",
        )


def test_rejects_short_password():
    with pytest.raises(ValidationError):
        UserRegister(
            full_name="Abdulaziz Abdurahman",
            phone_number="0912345678",
            password="123",
        )


def test_rejects_admin_field():
    with pytest.raises(ValidationError):
        UserRegister(
            full_name="Abdulaziz Abdurahman",
            phone_number="0912345678",
            password="securepass123",
            is_admin=True,
        )


def test_registration_trims_full_name():
    user = UserRegister(
        full_name="  Abdulaziz Abdurahman  ",
        phone_number="0912345678",
        password="securepass123",
    )

    assert user.full_name == "Abdulaziz Abdurahman"


def test_rejects_empty_full_name():
    with pytest.raises(ValidationError):
        UserRegister(
            full_name="   ",
            phone_number="0912345678",
            password="securepass123",
        )


def test_rejects_full_name_over_150_characters():
    with pytest.raises(ValidationError):
        UserRegister(
            full_name="A" * 151,
            phone_number="0912345678",
            password="securepass123",
        )


def test_profile_update_allows_omitted_full_name():
    update = UserProfileUpdate(email="user@example.com")

    assert update.model_dump(exclude_unset=True) == {"email": "user@example.com"}


def test_profile_update_rejects_null_full_name():
    with pytest.raises(ValidationError):
        UserProfileUpdate(full_name=None)


def test_profile_update_rejects_empty_full_name():
    with pytest.raises(ValidationError):
        UserProfileUpdate(full_name="   ")


def test_profile_update_normalizes_email():
    update = UserProfileUpdate(email="  USER@EXAMPLE.COM  ")

    assert update.email == "user@example.com"


def test_profile_update_allows_clearing_email():
    update = UserProfileUpdate(email=None)

    assert update.model_dump(exclude_unset=True) == {"email": None}


def test_profile_update_rejects_protected_fields():
    with pytest.raises(ValidationError):
        UserProfileUpdate(is_admin=True)
