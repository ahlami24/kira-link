from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.database import get_db
from app.main import app
from app.modules.catalogue.models import (
    PropertyCategory,
    PropertyTypeRentalPeriod,
)
from app.modules.catalogue.schemas import (
    PropertyCategoryCreate,
    PropertyTypeCreate,
    TranslationCreate,
)
from app.modules.catalogue.service import create_category, create_property_type
from app.modules.users.models import User
from tests.admin_mfa import verify_admin_sessions


@pytest.fixture
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


def create_admin_headers(client, db_session):
    registration = client.post(
        "/auth/register",
        json={
            "full_name": "Admin User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    assert registration.status_code == 201

    admin = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))
    admin.is_admin = True
    db_session.commit()

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    verify_admin_sessions(db_session, admin)
    assert login.status_code == 200

    return {"Authorization": f"Bearer {login.json()['access_token']}"}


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

    assert data["access_token"]
    assert data["refresh_token"]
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


def test_list_categories(client, db_session):
    create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
                TranslationCreate(locale="om", label="Mana jireenyaa"),
            ],
        ),
    )

    response = client.get("/catalogue/categories")

    assert response.status_code == 200

    data = response.json()

    assert len(data) == 1
    assert data[0]["slug"] == "residential"

    translations = {
        translation["locale"]: translation["label"]
        for translation in data[0]["translations"]
    }

    assert translations["en"] == "Residential"
    assert translations["om"] == "Mana jireenyaa"


def test_list_property_types(client, db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
                TranslationCreate(locale="om", label="Mana jireenyaa"),
            ],
        ),
    )

    response = client.get(f"/catalogue/categories/{category.id}/types")

    assert response.status_code == 200

    data = response.json()

    assert len(data) == 1
    assert data[0]["slug"] == "apartment"
    assert data[0]["category_id"] == str(category.id)

    translations = {
        translation["locale"]: translation["label"]
        for translation in data[0]["translations"]
    }

    assert translations["en"] == "Apartment"
    assert translations["om"] == "Mana jireenyaa"


def test_list_property_types_returns_404_for_unknown_category(client):
    response = client.get(f"/catalogue/categories/{uuid4()}/types")

    assert response.status_code == 404
    assert response.json()["detail"] == "Category not found."


def test_admin_can_create_category(client, db_session):
    registration = client.post(
        "/auth/register",
        json={
            "full_name": "Admin User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    assert registration.status_code == 201

    admin = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))
    admin.is_admin = True
    db_session.commit()

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    verify_admin_sessions(db_session, admin)
    token = login.json()["access_token"]

    response = client.post(
        "/catalogue/categories",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "slug": "residential",
            "translations": [
                {"locale": "en", "label": "Residential"},
                {"locale": "om", "label": "Mana jireenyaa"},
            ],
        },
    )

    assert response.status_code == 201
    assert response.json()["slug"] == "residential"
    assert len(response.json()["translations"]) == 2


def test_admin_can_update_category(client, db_session):
    registration = client.post(
        "/auth/register",
        json={
            "full_name": "Admin User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    assert registration.status_code == 201

    admin = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))
    admin.is_admin = True
    db_session.commit()

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    verify_admin_sessions(db_session, admin)
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    category_response = client.post(
        "/catalogue/categories",
        headers=headers,
        json={
            "slug": "residential",
            "translations": [
                {"locale": "en", "label": "Residential"},
                {"locale": "om", "label": "Mana jireenyaa"},
            ],
        },
    )
    assert category_response.status_code == 201

    category_id = category_response.json()["id"]

    response = client.patch(
        f"/catalogue/categories/{category_id}",
        headers=headers,
        json={
            "translations": [
                {"locale": "en", "label": "Homes"},
                {"locale": "am", "label": "መኖሪያ ቤቶች"},
            ],
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["id"] == category_id
    assert data["slug"] == "residential"
    assert len(data["translations"]) == 2
    assert {item["locale"] for item in data["translations"]} == {"en", "am"}


def test_regular_user_cannot_create_category(client):
    client.post(
        "/auth/register",
        json={
            "full_name": "Regular User",
            "phone_number": "0912345679",
            "password": "SecurePass123!",
        },
    )

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345679",
            "password": "SecurePass123!",
        },
    )
    token = login.json()["access_token"]

    response = client.post(
        "/catalogue/categories",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "slug": "residential",
            "translations": [
                {"locale": "en", "label": "Residential"},
            ],
        },
    )

    assert response.status_code == 403


def test_unauthenticated_user_cannot_create_category(client):
    response = client.post(
        "/catalogue/categories",
        json={
            "slug": "residential",
            "translations": [
                {"locale": "en", "label": "Residential"},
            ],
        },
    )

    assert response.status_code == 401


def test_admin_cannot_create_duplicate_category_slug(client, db_session):
    registration = client.post(
        "/auth/register",
        json={
            "full_name": "Admin User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    assert registration.status_code == 201

    admin = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))
    admin.is_admin = True
    db_session.commit()

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    verify_admin_sessions(db_session, admin)
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    payload = {
        "slug": "residential",
        "translations": [
            {"locale": "en", "label": "Residential"},
        ],
    }

    first_response = client.post(
        "/catalogue/categories",
        headers=headers,
        json=payload,
    )
    second_response = client.post(
        "/catalogue/categories",
        headers=headers,
        json=payload,
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 409


def test_admin_can_create_property_type(client, db_session):
    # Register and promote a user to admin.
    registration = client.post(
        "/auth/register",
        json={
            "full_name": "Admin User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    assert registration.status_code == 201

    admin = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))
    admin.is_admin = True
    db_session.commit()

    # Authenticate the admin.
    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    verify_admin_sessions(db_session, admin)
    token = login.json()["access_token"]

    # Create a parent category.
    category_response = client.post(
        "/catalogue/categories",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "slug": "residential",
            "translations": [
                {"locale": "en", "label": "Residential"},
            ],
        },
    )
    assert category_response.status_code == 201

    category_id = category_response.json()["id"]

    # Create a property type under that category.
    response = client.post(
        f"/catalogue/categories/{category_id}/types",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "slug": "apartment",
            "translations": [
                {"locale": "en", "label": "Apartment"},
                {"locale": "om", "label": "Apartimantii"},
            ],
        },
    )

    assert response.status_code == 201

    data = response.json()
    assert data["category_id"] == category_id
    assert data["slug"] == "apartment"
    assert len(data["translations"]) == 2


def test_admin_cannot_create_duplicate_property_type_slug(
    client,
    db_session,
):
    registration = client.post(
        "/auth/register",
        json={
            "full_name": "Admin User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    assert registration.status_code == 201

    admin = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))
    admin.is_admin = True
    db_session.commit()

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    verify_admin_sessions(db_session, admin)
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    category_response = client.post(
        "/catalogue/categories",
        headers=headers,
        json={
            "slug": "residential",
            "translations": [
                {"locale": "en", "label": "Residential"},
            ],
        },
    )
    assert category_response.status_code == 201

    category_id = category_response.json()["id"]

    type_data = {
        "slug": "apartment",
        "translations": [
            {"locale": "en", "label": "Apartment"},
        ],
    }

    first_response = client.post(
        f"/catalogue/categories/{category_id}/types",
        headers=headers,
        json=type_data,
    )
    assert first_response.status_code == 201

    duplicate_response = client.post(
        f"/catalogue/categories/{category_id}/types",
        headers=headers,
        json=type_data,
    )

    assert duplicate_response.status_code == 409


def test_regular_user_cannot_create_property_type(client):
    registration = client.post(
        "/auth/register",
        json={
            "full_name": "Regular User",
            "phone_number": "0912345679",
            "password": "SecurePass123!",
        },
    )
    assert registration.status_code == 201

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345679",
            "password": "SecurePass123!",
        },
    )
    token = login.json()["access_token"]

    response = client.post(
        "/catalogue/categories/00000000-0000-0000-0000-000000000001/types",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "slug": "apartment",
            "translations": [
                {"locale": "en", "label": "Apartment"},
            ],
        },
    )

    assert response.status_code == 403


def test_unauthenticated_user_cannot_create_property_type(client):
    response = client.post(
        "/catalogue/categories/00000000-0000-0000-0000-000000000001/types",
        json={
            "slug": "apartment",
            "translations": [
                {"locale": "en", "label": "Apartment"},
            ],
        },
    )

    assert response.status_code == 401


def test_admin_cannot_create_property_type_for_unknown_category(
    client,
    db_session,
):
    registration = client.post(
        "/auth/register",
        json={
            "full_name": "Admin User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    assert registration.status_code == 201

    admin = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))
    admin.is_admin = True
    db_session.commit()

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    verify_admin_sessions(db_session, admin)
    token = login.json()["access_token"]

    unknown_category_id = "00000000-0000-0000-0000-000000000001"

    response = client.post(
        f"/catalogue/categories/{unknown_category_id}/types",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "slug": "apartment",
            "translations": [
                {"locale": "en", "label": "Apartment"},
            ],
        },
    )

    assert response.status_code == 404
    assert response.json()["detail"] == ("Category does not exist or is inactive.")


def test_admin_cannot_create_property_type_for_inactive_category(
    client,
    db_session,
):
    registration = client.post(
        "/auth/register",
        json={
            "full_name": "Admin User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    assert registration.status_code == 201

    admin = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))
    admin.is_admin = True
    db_session.commit()

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    verify_admin_sessions(db_session, admin)
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    category_response = client.post(
        "/catalogue/categories",
        headers=headers,
        json={
            "slug": "residential",
            "translations": [
                {"locale": "en", "label": "Residential"},
            ],
        },
    )
    assert category_response.status_code == 201

    category_id = UUID(category_response.json()["id"])

    category = db_session.get(PropertyCategory, category_id)
    category.is_active = False
    db_session.commit()

    response = client.post(
        f"/catalogue/categories/{category_id}/types",
        headers=headers,
        json={
            "slug": "apartment",
            "translations": [
                {"locale": "en", "label": "Apartment"},
            ],
        },
    )

    assert response.status_code == 404


def test_regular_user_cannot_update_category(client, db_session):
    client.post(
        "/auth/register",
        json={
            "full_name": "Regular User",
            "phone_number": "0912345679",
            "password": "SecurePass123!",
        },
    )

    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345679",
            "password": "SecurePass123!",
        },
    )
    token = login.json()["access_token"]

    response = client.patch(
        f"/catalogue/categories/{category.id}",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "translations": [
                {"locale": "en", "label": "Homes"},
            ],
        },
    )

    assert response.status_code == 403


def test_unauthenticated_user_cannot_update_category(client, db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    response = client.patch(
        f"/catalogue/categories/{category.id}",
        json={
            "translations": [
                {"locale": "en", "label": "Homes"},
            ],
        },
    )

    assert response.status_code == 401


def test_admin_cannot_update_nonexistent_category(client, db_session):
    registration = client.post(
        "/auth/register",
        json={
            "full_name": "Admin User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    assert registration.status_code == 201

    admin = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))
    admin.is_admin = True
    db_session.commit()

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    verify_admin_sessions(db_session, admin)
    token = login.json()["access_token"]

    response = client.patch(
        f"/catalogue/categories/{uuid4()}",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "translations": [
                {"locale": "en", "label": "Homes"},
            ],
        },
    )

    assert response.status_code == 404


def test_admin_can_deactivate_category(client, db_session):
    client.post(
        "/auth/register",
        json={
            "full_name": "Admin User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    admin = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))
    admin.is_admin = True
    db_session.commit()

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    verify_admin_sessions(db_session, admin)
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    response = client.patch(
        f"/catalogue/categories/{category.id}/status",
        headers=headers,
        json={"is_active": False},
    )

    assert response.status_code == 200
    assert response.json()["is_active"] is False

    public_response = client.get("/catalogue/categories")

    assert public_response.status_code == 200
    assert all(item["id"] != str(category.id) for item in public_response.json())


def test_regular_user_cannot_deactivate_category(client, db_session):
    client.post(
        "/auth/register",
        json={
            "full_name": "Regular User",
            "phone_number": "0912345679",
            "password": "SecurePass123!",
        },
    )

    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345679",
            "password": "SecurePass123!",
        },
    )
    token = login.json()["access_token"]

    response = client.patch(
        f"/catalogue/categories/{category.id}/status",
        headers={"Authorization": f"Bearer {token}"},
        json={"is_active": False},
    )

    assert response.status_code == 403


def test_unauthenticated_user_cannot_deactivate_category(client, db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    response = client.patch(
        f"/catalogue/categories/{category.id}/status",
        json={"is_active": False},
    )

    assert response.status_code == 401


def test_admin_cannot_change_status_of_nonexistent_category(client, db_session):
    client.post(
        "/auth/register",
        json={
            "full_name": "Admin User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    admin = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))
    admin.is_admin = True
    db_session.commit()

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    verify_admin_sessions(db_session, admin)
    token = login.json()["access_token"]

    response = client.patch(
        f"/catalogue/categories/{uuid4()}/status",
        headers={"Authorization": f"Bearer {token}"},
        json={"is_active": False},
    )

    assert response.status_code == 404


def test_category_status_preserves_property_type_status(client, db_session):
    client.post(
        "/auth/register",
        json={
            "full_name": "Admin User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    admin = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))
    admin.is_admin = True
    db_session.commit()

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    verify_admin_sessions(db_session, admin)
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
            ],
        ),
    )

    # Deactivate the parent category.
    deactivate_response = client.patch(
        f"/catalogue/categories/{category.id}/status",
        headers=headers,
        json={"is_active": False},
    )

    assert deactivate_response.status_code == 200
    assert property_type.is_active is True

    # Property types are inaccessible while their parent is inactive.
    hidden_types_response = client.get(f"/catalogue/categories/{category.id}/types")
    assert hidden_types_response.status_code == 404

    # Reactivate the parent category.
    activate_response = client.patch(
        f"/catalogue/categories/{category.id}/status",
        headers=headers,
        json={"is_active": True},
    )

    assert activate_response.status_code == 200

    # The previously active property type becomes publicly accessible again.
    visible_types_response = client.get(f"/catalogue/categories/{category.id}/types")

    assert visible_types_response.status_code == 200
    assert len(visible_types_response.json()) == 1
    assert visible_types_response.json()[0]["slug"] == "apartment"


def test_admin_can_deactivate_property_type(client, db_session):
    client.post(
        "/auth/register",
        json={
            "full_name": "Admin User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    admin = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))
    admin.is_admin = True
    db_session.commit()

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    verify_admin_sessions(db_session, admin)
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
            ],
        ),
    )

    response = client.patch(
        f"/catalogue/categories/{category.id}/types/{property_type.id}/status",
        headers=headers,
        json={"is_active": False},
    )

    assert response.status_code == 200
    assert response.json()["is_active"] is False

    public_response = client.get(f"/catalogue/categories/{category.id}/types")

    assert public_response.status_code == 200
    assert all(item["id"] != str(property_type.id) for item in public_response.json())


def test_admin_can_reactivate_property_type(client, db_session):
    client.post(
        "/auth/register",
        json={
            "full_name": "Admin User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    admin = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))
    admin.is_admin = True
    db_session.commit()

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    verify_admin_sessions(db_session, admin)
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
            ],
        ),
    )

    property_type.is_active = False
    db_session.commit()

    response = client.patch(
        f"/catalogue/categories/{category.id}/types/{property_type.id}/status",
        headers=headers,
        json={"is_active": True},
    )

    assert response.status_code == 200
    assert response.json()["is_active"] is True

    public_response = client.get(f"/catalogue/categories/{category.id}/types")

    assert public_response.status_code == 200
    assert len(public_response.json()) == 1
    assert public_response.json()[0]["slug"] == "apartment"


def test_regular_user_cannot_change_property_type_status(client, db_session):
    client.post(
        "/auth/register",
        json={
            "full_name": "Regular User",
            "phone_number": "0912345679",
            "password": "SecurePass123!",
        },
    )

    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
            ],
        ),
    )

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345679",
            "password": "SecurePass123!",
        },
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    response = client.patch(
        f"/catalogue/categories/{category.id}/types/{property_type.id}/status",
        headers=headers,
        json={"is_active": False},
    )

    assert response.status_code == 403


def test_unauthenticated_user_cannot_change_property_type_status(client, db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
            ],
        ),
    )

    response = client.patch(
        f"/catalogue/categories/{category.id}/types/{property_type.id}/status",
        json={"is_active": False},
    )

    assert response.status_code == 401


def test_admin_cannot_change_status_of_nonexistent_property_type(client, db_session):
    client.post(
        "/auth/register",
        json={
            "full_name": "Admin User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    admin = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))
    admin.is_admin = True
    db_session.commit()

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    verify_admin_sessions(db_session, admin)
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    response = client.patch(
        f"/catalogue/categories/{category.id}/types/{uuid4()}/status",
        headers=headers,
        json={"is_active": False},
    )

    assert response.status_code == 404


def test_admin_cannot_change_property_type_status_through_wrong_category(
    client, db_session
):
    client.post(
        "/auth/register",
        json={
            "full_name": "Admin User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    admin = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))
    admin.is_admin = True
    db_session.commit()

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    verify_admin_sessions(db_session, admin)
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    another_category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="commercial",
            translations=[
                TranslationCreate(locale="en", label="Commercial"),
            ],
        ),
    )

    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
            ],
        ),
    )

    response = client.patch(
        f"/catalogue/categories/{another_category.id}/types/{property_type.id}/status",
        headers=headers,
        json={"is_active": False},
    )

    assert response.status_code == 404


def test_list_property_type_rental_periods(client, db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[TranslationCreate(locale="en", label="Residential")],
        ),
    )
    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[TranslationCreate(locale="en", label="Apartment")],
        ),
    )

    periods = db_session.scalars(
        select(PropertyTypeRentalPeriod).where(
            PropertyTypeRentalPeriod.property_type_id == property_type.id
        )
    ).all()
    periods_by_name = {period.period: period for period in periods}
    periods_by_name["hourly"].is_active = False
    periods_by_name["yearly"].display_order = 0
    periods_by_name["daily"].display_order = 1
    db_session.commit()

    response = client.get(
        f"/catalogue/property-types/{property_type.id}/rental-periods"
    )

    assert response.status_code == 200
    data = response.json()
    assert [item["period"] for item in data] == [
        "yearly",
        "daily",
        "weekly",
        "monthly",
    ]


def test_admin_can_update_property_type_rental_periods(client, db_session):
    client.post(
        "/auth/register",
        json={
            "full_name": "Admin User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    admin = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))
    admin.is_admin = True
    db_session.commit()

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    verify_admin_sessions(db_session, admin)
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[TranslationCreate(locale="en", label="Residential")],
        ),
    )
    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[TranslationCreate(locale="en", label="Apartment")],
        ),
    )

    response = client.put(
        f"/catalogue/property-types/{property_type.id}/rental-periods",
        headers=headers,
        json={
            "periods": [
                {"period": "hourly", "display_order": 0, "is_active": False},
                {"period": "daily", "display_order": 1, "is_active": True},
                {"period": "weekly", "display_order": 2, "is_active": True},
                {"period": "monthly", "display_order": 3, "is_active": True},
                {"period": "yearly", "display_order": 4, "is_active": False},
            ]
        },
    )

    assert response.status_code == 200
    assert len(response.json()) == 5

    public_response = client.get(
        f"/catalogue/property-types/{property_type.id}/rental-periods"
    )
    assert [item["period"] for item in public_response.json()] == [
        "daily",
        "weekly",
        "monthly",
    ]


def test_regular_user_cannot_update_property_type_rental_periods(client, db_session):
    registration = client.post(
        "/auth/register",
        json={
            "full_name": "Regular User",
            "phone_number": "0912345679",
            "password": "SecurePass123!",
        },
    )
    assert registration.status_code == 201

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345679",
            "password": "SecurePass123!",
        },
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    response = client.put(
        f"/catalogue/property-types/{uuid4()}/rental-periods",
        headers=headers,
        json={
            "periods": [
                {"period": period, "display_order": index, "is_active": True}
                for index, period in enumerate(
                    ["hourly", "daily", "weekly", "monthly", "yearly"]
                )
            ]
        },
    )

    assert response.status_code == 403


def test_unauthenticated_user_cannot_update_property_type_rental_periods(client):
    response = client.put(
        f"/catalogue/property-types/{uuid4()}/rental-periods",
        json={"periods": []},
    )

    assert response.status_code == 401


def test_update_property_type_rental_periods_rejects_missing_periods(
    client, db_session
):
    client.post(
        "/auth/register",
        json={
            "full_name": "Admin User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    admin = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))
    admin.is_admin = True
    db_session.commit()

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    verify_admin_sessions(db_session, admin)
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    response = client.put(
        f"/catalogue/property-types/{uuid4()}/rental-periods",
        headers=headers,
        json={"periods": [{"period": "daily", "display_order": 0, "is_active": True}]},
    )

    assert response.status_code == 422


def test_list_property_type_rental_periods_returns_404_for_unknown_type(client):
    response = client.get(f"/catalogue/property-types/{uuid4()}/rental-periods")

    assert response.status_code == 404


def test_admin_can_manage_property_field(client, db_session):
    headers = create_admin_headers(client, db_session)

    response = client.post(
        "/catalogue/property-fields",
        headers=headers,
        json={
            "key": "furnishing",
            "field_type": "select",
            "translations": [
                {"locale": "en", "label": "Furnishing"},
                {"locale": "om", "label": "Meeshaa"},
            ],
            "options": [
                {
                    "value": "furnished",
                    "display_order": 0,
                    "translations": [
                        {"locale": "en", "label": "Furnished"},
                    ],
                },
                {
                    "value": "unfurnished",
                    "display_order": 1,
                    "translations": [
                        {"locale": "en", "label": "Unfurnished"},
                    ],
                },
            ],
        },
    )

    assert response.status_code == 201
    field = response.json()
    assert field["key"] == "furnishing"
    assert len(field["options"]) == 2

    field_id = field["id"]

    list_response = client.get(
        "/catalogue/property-fields",
        headers=headers,
    )
    assert list_response.status_code == 200
    assert any(item["id"] == field_id for item in list_response.json())

    get_response = client.get(
        f"/catalogue/property-fields/{field_id}",
        headers=headers,
    )
    assert get_response.status_code == 200

    update_response = client.put(
        f"/catalogue/property-fields/{field_id}/configuration",
        headers=headers,
        json={
            "translations": [
                {"locale": "en", "label": "Furniture status"},
            ],
            "options": [
                {
                    "value": "furnished",
                    "display_order": 0,
                    "translations": [
                        {"locale": "en", "label": "Fully furnished"},
                    ],
                },
            ],
        },
    )
    assert update_response.status_code == 200
    assert len(update_response.json()["options"]) == 2

    status_response = client.patch(
        f"/catalogue/property-fields/{field_id}/status",
        headers=headers,
        json={"is_active": False},
    )
    assert status_response.status_code == 200
    assert status_response.json()["is_active"] is False


def test_admin_can_assign_fields_and_public_endpoint_returns_localized_fields(
    client, db_session
):
    headers = create_admin_headers(client, db_session)

    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )
    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
            ],
        ),
    )

    field_response = client.post(
        "/catalogue/property-fields",
        headers=headers,
        json={
            "key": "bedrooms",
            "field_type": "number",
            "translations": [
                {"locale": "en", "label": "Bedrooms"},
                {"locale": "om", "label": "Kutaa ciisichaa"},
            ],
        },
    )
    assert field_response.status_code == 201
    field_id = field_response.json()["id"]

    assignment_response = client.put(
        f"/catalogue/property-types/{property_type.id}/fields",
        headers=headers,
        json={
            "fields": [
                {
                    "field_id": field_id,
                    "is_required": True,
                    "display_order": 0,
                    "is_active": True,
                },
            ],
        },
    )

    assert assignment_response.status_code == 200
    assert assignment_response.json()[0]["is_required"] is True

    public_response = client.get(
        f"/catalogue/property-types/{property_type.id}/fields",
        params={"locale": "om"},
    )

    assert public_response.status_code == 200
    assert public_response.json() == [
        {
            "key": "bedrooms",
            "field_type": "number",
            "is_required": True,
            "display_order": 0,
            "label": "Kutaa ciisichaa",
            "options": [],
        },
    ]


def test_property_field_admin_endpoints_require_admin(client, db_session):
    client.post(
        "/auth/register",
        json={
            "full_name": "Regular User",
            "phone_number": "0912345679",
            "password": "SecurePass123!",
        },
    )

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345679",
            "password": "SecurePass123!",
        },
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    response = client.get(
        "/catalogue/property-fields",
        headers=headers,
    )
    assert response.status_code == 403

    response = client.post(
        "/catalogue/property-fields",
        headers=headers,
        json={
            "key": "bedrooms",
            "field_type": "number",
            "translations": [
                {"locale": "en", "label": "Bedrooms"},
            ],
        },
    )
    assert response.status_code == 403


def test_property_field_admin_endpoints_reject_unauthenticated_requests(client):
    response = client.get("/catalogue/property-fields")
    assert response.status_code == 401

    response = client.post(
        "/catalogue/property-fields",
        json={
            "key": "bedrooms",
            "field_type": "number",
            "translations": [
                {"locale": "en", "label": "Bedrooms"},
            ],
        },
    )
    assert response.status_code == 401


def test_property_field_routes_handle_not_found_and_invalid_configuration(
    client, db_session
):
    headers = create_admin_headers(client, db_session)

    missing_field = client.get(
        f"/catalogue/property-fields/{uuid4()}",
        headers=headers,
    )
    assert missing_field.status_code == 404

    missing_type = client.put(
        f"/catalogue/property-types/{uuid4()}/fields",
        headers=headers,
        json={"fields": []},
    )
    assert missing_type.status_code == 404

    invalid_field = client.post(
        "/catalogue/property-fields",
        headers=headers,
        json={
            "key": "parking",
            "field_type": "select",
            "translations": [
                {"locale": "en", "label": "Parking"},
            ],
            "options": [
                {
                    "value": "available",
                    "is_active": False,
                    "translations": [
                        {"locale": "en", "label": "Available"},
                    ],
                },
            ],
        },
    )
    assert invalid_field.status_code == 422


def test_refresh_tokens_successfully(client):
    registration = client.post(
        "/auth/register",
        json={
            "full_name": "Refresh User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    assert registration.status_code == 201

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    assert login.status_code == 200
    old_refresh_token = login.json()["refresh_token"]

    response = client.post(
        "/auth/refresh",
        json={"refresh_token": old_refresh_token},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["access_token"]
    assert data["refresh_token"]
    assert data["refresh_token"] != old_refresh_token
    assert data["token_type"] == "bearer"


def test_refresh_rejects_unknown_token(client):
    response = client.post(
        "/auth/refresh",
        json={"refresh_token": "unknown-refresh-token"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid or expired refresh token."
    assert response.headers["www-authenticate"] == "Bearer"


def test_refresh_token_reuse_revokes_session(client):
    client.post(
        "/auth/register",
        json={
            "full_name": "Refresh User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    original_access_token = login.json()["access_token"]
    old_refresh_token = login.json()["refresh_token"]

    first_refresh = client.post(
        "/auth/refresh",
        json={"refresh_token": old_refresh_token},
    )
    assert first_refresh.status_code == 200
    replacement_access_token = first_refresh.json()["access_token"]
    replacement_token = first_refresh.json()["refresh_token"]

    replay = client.post(
        "/auth/refresh",
        json={"refresh_token": old_refresh_token},
    )
    assert replay.status_code == 401
    assert replay.json()["detail"] == "Refresh token reuse detected."

    replacement_replay = client.post(
        "/auth/refresh",
        json={"refresh_token": replacement_token},
    )
    assert replacement_replay.status_code == 401
    assert replacement_replay.json()["detail"] == "Invalid or expired refresh token."

    original_access_response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {original_access_token}"},
    )
    replacement_access_response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {replacement_access_token}"},
    )

    assert original_access_response.status_code == 401
    assert replacement_access_response.status_code == 401


def test_logout_revokes_current_session_and_refresh_token(client):
    registration = client.post(
        "/auth/register",
        json={
            "full_name": "Logout User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    assert registration.status_code == 201

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    assert login.status_code == 200

    tokens = login.json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    logout = client.post("/auth/logout", headers=headers)

    assert logout.status_code == 204
    assert logout.content == b""

    current_user = client.get("/auth/me", headers=headers)
    assert current_user.status_code == 401

    refresh = client.post(
        "/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )
    assert refresh.status_code == 401


def test_logout_only_revokes_current_session(client):
    registration = client.post(
        "/auth/register",
        json={
            "full_name": "Multi Session User",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    assert registration.status_code == 201

    first_login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    second_login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )

    assert first_login.status_code == 200
    assert second_login.status_code == 200

    first_tokens = first_login.json()
    second_tokens = second_login.json()

    logout = client.post(
        "/auth/logout",
        headers={
            "Authorization": f"Bearer {first_tokens['access_token']}",
        },
    )
    assert logout.status_code == 204

    first_session_response = client.get(
        "/auth/me",
        headers={
            "Authorization": f"Bearer {first_tokens['access_token']}",
        },
    )
    second_session_response = client.get(
        "/auth/me",
        headers={
            "Authorization": f"Bearer {second_tokens['access_token']}",
        },
    )

    assert first_session_response.status_code == 401
    assert second_session_response.status_code == 200

    first_refresh = client.post(
        "/auth/refresh",
        json={"refresh_token": first_tokens["refresh_token"]},
    )
    second_refresh = client.post(
        "/auth/refresh",
        json={"refresh_token": second_tokens["refresh_token"]},
    )

    assert first_refresh.status_code == 401
    assert second_refresh.status_code == 200


def test_logout_requires_authentication(client):
    response = client.post("/auth/logout")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
