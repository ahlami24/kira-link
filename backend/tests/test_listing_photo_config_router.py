from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import settings
from app.core.database import get_db
from app.core.security import create_access_token
from app.main import app
from app.modules.listings.models import ListingPhotoConfig, ListingPhotoConfigAudit
from app.modules.users.models import AuthSession, User


@pytest.fixture
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


def create_user(db_session, *, is_admin=False):
    user = User(
        full_name="Photo Config User",
        phone_number="+251900000081" if is_admin else "+251900000082",
        password_hash="test-password-hash",
        is_admin=is_admin,
    )
    db_session.add(user)
    db_session.commit()
    return user


def auth_headers(db_session, user):
    auth_session = AuthSession(
        user_id=user.id,
        expires_at=datetime.now(UTC)
        + timedelta(days=settings.AUTH_SESSION_EXPIRE_DAYS),
        admin_mfa_verified_at=datetime.now(UTC) if user.is_admin else None,
    )
    db_session.add(auth_session)
    db_session.flush()

    return {
        "Authorization": (
            f"Bearer {create_access_token(str(user.id), str(auth_session.id))}"
        ),
    }


def test_admin_can_get_listing_photo_config(client, db_session):
    admin = create_user(db_session, is_admin=True)

    response = client.get(
        "/listings/admin/photo-config",
        headers=auth_headers(db_session, admin),
    )

    assert response.status_code == 200
    assert response.json()["id"] == 1
    assert response.json()["max_photos"] == 5
    assert response.json()["updated_by"] is None
    assert response.json()["updated_at"] is not None


def test_admin_can_update_listing_photo_config(client, db_session):
    admin = create_user(db_session, is_admin=True)

    response = client.patch(
        "/listings/admin/photo-config",
        headers=auth_headers(db_session, admin),
        json={
            "max_photos": 8,
            "reason": "Increase photo allowance",
        },
    )

    assert response.status_code == 200
    assert response.json()["max_photos"] == 8
    assert response.json()["updated_by"] == str(admin.id)

    config = db_session.get(ListingPhotoConfig, 1)
    assert config.max_photos == 8

    audit = db_session.scalar(select(ListingPhotoConfigAudit))
    assert audit is not None
    assert audit.max_photos_before == 5
    assert audit.max_photos_after == 8
    assert audit.reason == "Increase photo allowance"
    assert audit.changed_by == admin.id


def test_non_admin_cannot_get_listing_photo_config(client, db_session):
    user = create_user(db_session)

    response = client.get(
        "/listings/admin/photo-config",
        headers=auth_headers(db_session, user),
    )

    assert response.status_code == 403


def test_non_admin_cannot_update_listing_photo_config(client, db_session):
    user = create_user(db_session)

    response = client.patch(
        "/listings/admin/photo-config",
        headers=auth_headers(db_session, user),
        json={"max_photos": 8, "reason": "Unauthorized"},
    )

    assert response.status_code == 403
    assert db_session.get(ListingPhotoConfig, 1).max_photos == 5
    assert db_session.scalar(select(ListingPhotoConfigAudit)) is None


def test_unauthenticated_user_cannot_access_listing_photo_config(client):
    get_response = client.get("/listings/admin/photo-config")
    patch_response = client.patch(
        "/listings/admin/photo-config",
        json={"max_photos": 8, "reason": "Unauthenticated"},
    )

    assert get_response.status_code == 401
    assert patch_response.status_code == 401


@pytest.mark.parametrize(
    "payload",
    [
        {"max_photos": 0, "reason": "Invalid"},
        {"max_photos": -1, "reason": "Invalid"},
        {"max_photos": True, "reason": "Boolean is not an integer"},
        {"max_photos": 1, "reason": "Below submission minimum"},
        {"max_photos": 8, "reason": "   "},
        {"max_photos": 8, "reason": "Valid", "updated_by": "forbidden"},
    ],
)
def test_invalid_listing_photo_config_update_is_rejected(
    client,
    db_session,
    payload,
):
    admin = create_user(db_session, is_admin=True)

    response = client.patch(
        "/listings/admin/photo-config",
        headers=auth_headers(db_session, admin),
        json=payload,
    )

    assert response.status_code == 422
    assert db_session.get(ListingPhotoConfig, 1).max_photos == 5
    assert db_session.scalar(select(ListingPhotoConfigAudit)) is None


def test_admin_cannot_submit_unchanged_photo_config(client, db_session):
    admin = create_user(db_session, is_admin=True)

    response = client.patch(
        "/listings/admin/photo-config",
        headers=auth_headers(db_session, admin),
        json={"max_photos": 5, "reason": "No actual change"},
    )

    assert response.status_code == 409
    assert db_session.get(ListingPhotoConfig, 1).max_photos == 5
    assert db_session.scalar(select(ListingPhotoConfigAudit)) is None


def test_admin_gets_404_when_photo_config_is_missing(client, db_session):
    admin = create_user(db_session, is_admin=True)
    db_session.delete(db_session.get(ListingPhotoConfig, 1))
    db_session.commit()

    response = client.get(
        "/listings/admin/photo-config",
        headers=auth_headers(db_session, admin),
    )

    assert response.status_code == 404
