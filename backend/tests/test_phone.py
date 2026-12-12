import pytest

from app.modules.users.phone import normalize_phone_number


def test_normalizes_ethiopian_local_number():
    result = normalize_phone_number("0912345678")

    assert result == "+251912345678"


def test_accepts_international_number():
    result = normalize_phone_number("+251912345678")

    assert result == "+251912345678"


def test_rejects_invalid_phone_number():
    with pytest.raises(ValueError):
        normalize_phone_number("12345")

def test_rejects_invalid_ethiopian_number():
    with pytest.raises(ValueError):
        normalize_phone_number("09123456789")  