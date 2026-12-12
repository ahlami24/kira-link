import pytest
from fastapi.testclient import TestClient

from app.core.database import get_db
from app.main import app


@pytest.fixture
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


def test_register_user(client):
    response = client.post(
        "/auth/register",
        json={
            "full_name": "Abdulaziz Abdurahman",
            "phone_number": "0912345678",
            "email": "user@example.com",
            "password": "SecurePass123!",
        },
    )

    assert response.status_code == 201

    data = response.json()

    assert data["phone_number"] == "+251912345678"
    assert data["email"] == "user@example.com"
    assert data["is_active"] is True

    assert "password" not in data
    assert "password_hash" not in data
    assert "is_admin" not in data


def test_register_duplicate_phone(client):
    payload = {
        "full_name": "Abdulaziz Abdurahman",
        "phone_number": "0912345678",
        "password": "SecurePass123!",
    }

    first_response = client.post("/auth/register", json=payload)
    second_response = client.post("/auth/register", json=payload)

    assert first_response.status_code == 201
    assert second_response.status_code == 409


def test_register_duplicate_email(client):
    first_response = client.post(
        "/auth/register",
        json={
            "full_name": "Abdulaziz Abdurahman",
            "phone_number": "0912345678",
            "email": "user@example.com",
            "password": "SecurePass123!",
        },
    )

    second_response = client.post(
        "/auth/register",
        json={
            "full_name": "Abdulaziz Abdurahman",
            "phone_number": "0912345679",
            "email": "user@example.com",
            "password": "SecurePass123!",
        },
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 409


def test_login_user(client):
    client.post(
        "/auth/register",
        json={
            "full_name": "Abdulaziz Abdurahman",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    response = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert "access_token" in data
    assert data["token_type"] == "bearer"


def test_login_with_incorrect_password(client):
    client.post(
        "/auth/register",
        json={
            "full_name": "Abdulaziz Abdurahman",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    response = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "WrongPassword123!",
        },
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect phone number or password."
    assert response.headers["www-authenticate"] == "Bearer"


def test_login_with_unknown_phone_number(client):
    response = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect phone number or password."


def test_login_rejects_invalid_request(client):
    response = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
        },
    )

    assert response.status_code == 422


def test_get_current_user(client):
    client.post(
        "/auth/register",
        json={
            "full_name": "Abdulaziz Abdurahman",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    login_response = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    token = login_response.json()["access_token"]

    response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json()["phone_number"] == "+251912345678"
    assert "password_hash" not in response.json()


def test_get_current_user_without_token(client):
    response = client.get("/auth/me")

    assert response.status_code == 401


def test_get_current_user_with_invalid_token(client):
    response = client.get(
        "/auth/me",
        headers={"Authorization": "Bearer invalid.token.here"},
    )

    assert response.status_code == 401


def test_deactivated_user_cannot_use_existing_token(client, db_session):
    from sqlalchemy import select

    from app.modules.users.models import User

    client.post(
        "/auth/register",
        json={
            "full_name": "Abdulaziz Abdurahman",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    login_response = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    token = login_response.json()["access_token"]

    user = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))
    user.is_active = False
    db_session.commit()

    response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401


def test_update_current_user_profile(client):
    client.post(
        "/auth/register",
        json={
            "full_name": "Old Name",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    login_response = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    token = login_response.json()["access_token"]

    response = client.patch(
        "/users/me",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "full_name": "New Name",
            "email": "NEW@example.com",
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["full_name"] == "New Name"
    assert data["email"] == "new@example.com"
    assert data["phone_number"] == "+251912345678"
    assert "password_hash" not in data
    assert "is_admin" not in data


def test_update_profile_without_token(client):
    response = client.patch(
        "/users/me",
        json={"full_name": "New Name"},
    )

    assert response.status_code == 401


def test_update_profile_rejects_protected_fields(client):
    client.post(
        "/auth/register",
        json={
            "full_name": "Old Name",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    login_response = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    token = login_response.json()["access_token"]

    response = client.patch(
        "/users/me",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "full_name": "New Name",
            "is_admin": True,
        },
    )

    assert response.status_code == 422


def test_update_profile_with_empty_payload(client):
    client.post(
        "/auth/register",
        json={
            "full_name": "Old Name",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    login_response = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    token = login_response.json()["access_token"]

    response = client.patch(
        "/users/me",
        headers={"Authorization": f"Bearer {token}"},
        json={},
    )

    assert response.status_code == 422


def test_update_profile_with_duplicate_email(client):
    # Register two users
    client.post(
        "/auth/register",
        json={
            "full_name": "User One",
            "phone_number": "+251911111111",
            "email": "one@example.com",
            "password": "StrongPassword123!",
        },
    )

    client.post(
        "/auth/register",
        json={
            "full_name": "User Two",
            "phone_number": "+251922222222",
            "email": "two@example.com",
            "password": "StrongPassword123!",
        },
    )

    # Login as the first user
    login_response = client.post(
        "/auth/login",
        json={
            "phone_number": "+251911111111",
            "password": "StrongPassword123!",
        },
    )

    token = login_response.json()["access_token"]

    # Try to use the second user's email
    response = client.patch(
        "/users/me",
        headers={"Authorization": f"Bearer {token}"},
        json={"email": "two@example.com"},
    )

    assert response.status_code == 409
