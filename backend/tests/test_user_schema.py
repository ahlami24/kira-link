import pytest
from pydantic import ValidationError

from app.modules.users.schemas import UserRegister


def test_registration_normalizes_phone_number():
    user = UserRegister(
        phone_number="0912345678",
        password="securepass123",
    )

    assert user.phone_number == "+251912345678"


def test_registration_normalizes_email():
    user = UserRegister(
        phone_number="0912345678",
        email="  USER@EXAMPLE.COM ",
        password="securepass123",
    )

    assert user.email == "user@example.com"


def test_email_is_optional():
    user = UserRegister(
        phone_number="0912345678",
        password="securepass123",
    )

    assert user.email is None


def test_rejects_invalid_email():
    with pytest.raises(ValidationError):
        UserRegister(
            phone_number="0912345678",
            email="not-an-email",
            password="securepass123",
        )


def test_rejects_short_password():
    with pytest.raises(ValidationError):
        UserRegister(
            phone_number="0912345678",
            password="123",
        )


def test_rejects_admin_field():
    with pytest.raises(ValidationError):
        UserRegister(
            phone_number="0912345678",
            password="securepass123",
            is_admin=True,
        )