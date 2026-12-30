from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.database import get_db
from app.core.security import create_access_token
from app.main import app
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
        full_name="Reconciliation User",
        phone_number="+251900000099" if is_admin else "+251900000001",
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


def test_admin_can_get_payment_reconciliation(client, db_session):
    admin = create_user(db_session, is_admin=True)

    response = client.get(
        "/admin/payment-reconciliation",
        headers=auth_headers(db_session, admin),
    )

    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "pagination": {"limit": 50, "offset": 0, "total": 0},
        "summary": {
            "counts_by_status": {
                "pending": 0,
                "confirmed": 0,
                "rejected": 0,
            },
            "amounts_by_currency": [],
        },
    }


def test_non_admin_cannot_get_payment_reconciliation(client, db_session):
    user = create_user(db_session)

    response = client.get(
        "/admin/payment-reconciliation",
        headers=auth_headers(db_session, user),
    )

    assert response.status_code == 403


def test_unauthenticated_user_cannot_get_payment_reconciliation(
    client,
):
    response = client.get("/admin/payment-reconciliation")

    assert response.status_code == 401


@pytest.mark.parametrize(
    "params",
    [
        {
            "created_from": datetime(2026, 1, 3, tzinfo=UTC).isoformat(),
            "created_before": datetime(2026, 1, 2, tzinfo=UTC).isoformat(),
        },
        {"created_from": "2026-01-01T00:00:00"},
        {"created_before": "2026-01-01T00:00:00"},
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
    ],
)
def test_invalid_payment_reconciliation_query_is_rejected(client, db_session, params):
    admin = create_user(db_session, is_admin=True)

    response = client.get(
        "/admin/payment-reconciliation",
        headers=auth_headers(db_session, admin),
        params=params,
    )

    assert response.status_code == 422
