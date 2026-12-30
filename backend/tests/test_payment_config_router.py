from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import settings
from app.core.database import get_db
from app.core.security import create_access_token
from app.main import app
from app.modules.payments.models import PaymentConfig, PaymentConfigAudit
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
        full_name="Test User",
        phone_number="+251900000001" if is_admin else "+251900000002",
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

    token = create_access_token(str(user.id), str(auth_session.id))

    return {"Authorization": f"Bearer {token}"}


def create_payment_config(db_session):
    config = PaymentConfig(
        id=1,
        payment_window_hours=24,
        max_payment_attempts=3,
    )
    db_session.add(config)
    db_session.commit()
    return config


def test_admin_can_get_payment_config(client, db_session):
    admin = create_user(db_session, is_admin=True)
    create_payment_config(db_session)

    response = client.get(
        "/admin/payment-config",
        headers=auth_headers(db_session, admin),
    )

    assert response.status_code == 200

    data = response.json()

    assert data["id"] == 1
    assert data["payment_window_hours"] == 24
    assert data["max_payment_attempts"] == 3
    assert data["updated_by"] is None
    assert data["updated_at"] is not None


def test_admin_can_update_payment_config(client, db_session):
    admin = create_user(db_session, is_admin=True)
    create_payment_config(db_session)

    response = client.patch(
        "/admin/payment-config",
        headers=auth_headers(db_session, admin),
        json={
            "payment_window_hours": 48,
            "max_payment_attempts": 5,
            "reason": "Adjust payment policy",
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["payment_window_hours"] == 48
    assert data["max_payment_attempts"] == 5
    assert data["updated_by"] == str(admin.id)

    config = db_session.get(PaymentConfig, 1)

    assert config.payment_window_hours == 48
    assert config.max_payment_attempts == 5

    audit = db_session.scalar(select(PaymentConfigAudit))

    assert audit is not None
    assert audit.payment_window_hours_before == 24
    assert audit.payment_window_hours_after == 48
    assert audit.max_payment_attempts_before == 3
    assert audit.max_payment_attempts_after == 5
    assert audit.reason == "Adjust payment policy"
    assert audit.changed_by == admin.id


def test_admin_can_update_only_one_setting(client, db_session):
    admin = create_user(db_session, is_admin=True)
    create_payment_config(db_session)

    response = client.patch(
        "/admin/payment-config",
        headers=auth_headers(db_session, admin),
        json={
            "payment_window_hours": 72,
            "reason": "Extend payment window",
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["payment_window_hours"] == 72
    assert data["max_payment_attempts"] == 3


def test_non_admin_cannot_get_payment_config(client, db_session):
    user = create_user(db_session)
    create_payment_config(db_session)

    response = client.get(
        "/admin/payment-config",
        headers=auth_headers(db_session, user),
    )

    assert response.status_code == 403


def test_non_admin_cannot_update_payment_config(client, db_session):
    user = create_user(db_session)
    create_payment_config(db_session)

    response = client.patch(
        "/admin/payment-config",
        headers=auth_headers(db_session, user),
        json={
            "payment_window_hours": 48,
            "reason": "Unauthorized change",
        },
    )

    assert response.status_code == 403

    config = db_session.get(PaymentConfig, 1)
    assert config.payment_window_hours == 24

    assert db_session.scalar(select(PaymentConfigAudit)) is None


def test_unauthenticated_user_cannot_access_payment_config(
    client,
    db_session,
):
    create_payment_config(db_session)

    get_response = client.get("/admin/payment-config")

    patch_response = client.patch(
        "/admin/payment-config",
        json={
            "payment_window_hours": 48,
            "reason": "Unauthenticated change",
        },
    )

    assert get_response.status_code == 401
    assert patch_response.status_code == 401


@pytest.mark.parametrize(
    "payload",
    [
        {
            "payment_window_hours": 0,
            "reason": "Invalid window",
        },
        {
            "payment_window_hours": -5,
            "reason": "Invalid window",
        },
        {
            "max_payment_attempts": 0,
            "reason": "Invalid attempt limit",
        },
        {
            "max_payment_attempts": -1,
            "reason": "Invalid attempt limit",
        },
        {
            "payment_window_hours": True,
            "reason": "Boolean is not an integer setting",
        },
        {
            "reason": "No settings supplied",
        },
        {
            "payment_window_hours": 48,
            "reason": "   ",
        },
        {
            "payment_window_hours": 48,
            "reason": "Valid reason",
            "updated_by": "00000000-0000-0000-0000-000000000001",
        },
    ],
)
def test_invalid_payment_config_update_is_rejected(
    client,
    db_session,
    payload,
):
    admin = create_user(db_session, is_admin=True)
    create_payment_config(db_session)

    response = client.patch(
        "/admin/payment-config",
        headers=auth_headers(db_session, admin),
        json=payload,
    )

    assert response.status_code == 422

    config = db_session.get(PaymentConfig, 1)

    assert config.payment_window_hours == 24
    assert config.max_payment_attempts == 3
    assert db_session.scalar(select(PaymentConfigAudit)) is None


def test_admin_cannot_submit_unchanged_configuration(
    client,
    db_session,
):
    admin = create_user(db_session, is_admin=True)
    create_payment_config(db_session)

    response = client.patch(
        "/admin/payment-config",
        headers=auth_headers(db_session, admin),
        json={
            "payment_window_hours": 24,
            "max_payment_attempts": 3,
            "reason": "No actual change",
        },
    )

    assert response.status_code == 409

    config = db_session.get(PaymentConfig, 1)

    assert config.payment_window_hours == 24
    assert config.max_payment_attempts == 3
    assert db_session.scalar(select(PaymentConfigAudit)) is None


def test_admin_gets_404_when_payment_config_is_missing(
    client,
    db_session,
):
    admin = create_user(db_session, is_admin=True)

    response = client.get(
        "/admin/payment-config",
        headers=auth_headers(db_session, admin),
    )

    assert response.status_code == 404
