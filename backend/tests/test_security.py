from app.core.security import hash_password, verify_password


def test_hash_password_does_not_return_plaintext():
    password = "securepass123"

    hashed = hash_password(password)

    assert hashed != password


def test_verify_correct_password():
    password = "securepass123"
    hashed = hash_password(password)

    assert verify_password(password, hashed) is True


def test_reject_incorrect_password():
    hashed = hash_password("securepass123")

    assert verify_password("wrongpassword", hashed) is False


def test_same_password_produces_different_hashes():
    password = "securepass123"

    first_hash = hash_password(password)
    second_hash = hash_password(password)

    assert first_hash != second_hash
    assert verify_password(password, first_hash)
    assert verify_password(password, second_hash)