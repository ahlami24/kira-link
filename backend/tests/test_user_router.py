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
            "phone_number": "0912345678",
            "email": "user@example.com",
            "password": "SecurePass123!",
        },
    )

    second_response = client.post(
        "/auth/register",
        json={
            "phone_number": "0912345679",
            "email": "user@example.com",
            "password": "SecurePass123!",
        },
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 409