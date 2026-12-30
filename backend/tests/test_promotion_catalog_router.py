from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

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


def create_headers(db_session, *, is_admin=True):
    user = User(
        full_name="Promotion Test User",
        phone_number="+251911000201" if is_admin else "+251911000202",
        password_hash="test-password-hash",
        is_admin=is_admin,
    )
    db_session.add(user)
    db_session.commit()

    auth_session = AuthSession(
        user_id=user.id,
        expires_at=datetime.now(UTC)
        + timedelta(days=settings.AUTH_SESSION_EXPIRE_DAYS),
        admin_mfa_verified_at=datetime.now(UTC) if user.is_admin else None,
    )
    db_session.add(auth_session)
    db_session.commit()

    return {
        "Authorization": (
            f"Bearer {create_access_token(str(user.id), str(auth_session.id))}"
        ),
    }


def create_type(client, headers, **overrides):
    payload = {
        "code": "featured",
        "display_name": "Featured",
        "description": "Featured listing promotion.",
        "display_order": 1,
    }
    payload.update(overrides)
    return client.post(
        "/admin/promotion-types",
        headers=headers,
        json=payload,
    )


def create_plan(client, headers, promotion_type_id, **overrides):
    payload = {
        "duration_days": 7,
        "amount": "50.00",
    }
    payload.update(overrides)
    return client.post(
        f"/admin/promotion-types/{promotion_type_id}/plans",
        headers=headers,
        json=payload,
    )


def test_admin_can_create_promotion_type_and_plan(client, db_session):
    headers = create_headers(db_session)

    type_response = create_type(client, headers)
    assert type_response.status_code == 201

    promotion_type = type_response.json()
    assert promotion_type["code"] == "featured"
    assert promotion_type["display_name"] == "Featured"
    assert promotion_type["is_active"] is True

    plan_response = create_plan(
        client,
        headers,
        promotion_type["id"],
    )
    assert plan_response.status_code == 201

    plan = plan_response.json()
    assert plan["promotion_type_id"] == promotion_type["id"]
    assert plan["version"] == 1
    assert Decimal(plan["amount"]) == Decimal("50.00")
    assert plan["currency"] == "ETB"
    assert plan["duration_days"] == 7
    assert plan["is_active"] is True


def test_admin_can_filter_promotion_types_and_plans(client, db_session):
    headers = create_headers(db_session)

    featured = create_type(client, headers)
    urgent = create_type(
        client,
        headers,
        code="urgent",
        display_name="Urgent",
        display_order=2,
    )
    assert featured.status_code == urgent.status_code == 201

    featured_id = featured.json()["id"]
    urgent_id = urgent.json()["id"]

    featured_plan = create_plan(client, headers, featured_id)
    urgent_plan = create_plan(
        client,
        headers,
        urgent_id,
        duration_days=14,
        amount="90.00",
    )
    assert featured_plan.status_code == urgent_plan.status_code == 201

    inactive_response = client.patch(
        f"/admin/promotion-types/{urgent_id}/status",
        headers=headers,
        json={"is_active": False},
    )
    assert inactive_response.status_code == 200

    active_types = client.get(
        "/admin/promotion-types",
        headers=headers,
        params={"is_active": True},
    )
    inactive_types = client.get(
        "/admin/promotion-types",
        headers=headers,
        params={"is_active": False},
    )
    assert [item["id"] for item in active_types.json()] == [featured_id]
    assert [item["id"] for item in inactive_types.json()] == [urgent_id]

    plans = client.get(
        "/admin/promotion-plans",
        headers=headers,
        params={"promotion_type_id": featured_id, "is_active": True},
    )
    assert plans.status_code == 200
    assert [item["id"] for item in plans.json()] == [featured_plan.json()["id"]]


def test_inactive_type_rejects_plan_creation_and_reactivation(
    client,
    db_session,
):
    headers = create_headers(db_session)
    promotion_type = create_type(client, headers).json()
    plan = create_plan(client, headers, promotion_type["id"]).json()

    deactivated_plan = client.patch(
        f"/admin/promotion-plans/{plan['id']}/status",
        headers=headers,
        json={"is_active": False},
    )
    assert deactivated_plan.status_code == 200

    deactivated_type = client.patch(
        f"/admin/promotion-types/{promotion_type['id']}/status",
        headers=headers,
        json={"is_active": False},
    )
    assert deactivated_type.status_code == 200

    create_response = create_plan(
        client,
        headers,
        promotion_type["id"],
        duration_days=14,
    )
    assert create_response.status_code == 409

    reactivate_response = client.patch(
        f"/admin/promotion-plans/{plan['id']}/status",
        headers=headers,
        json={"is_active": True},
    )
    assert reactivate_response.status_code == 409


def test_public_catalog_only_exposes_active_types_and_plans(
    client,
    db_session,
):
    headers = create_headers(db_session)

    featured = create_type(client, headers).json()
    urgent = create_type(
        client,
        headers,
        code="urgent",
        display_name="Urgent",
        display_order=2,
    ).json()

    featured_plan = create_plan(
        client,
        headers,
        featured["id"],
    ).json()
    inactive_plan = create_plan(
        client,
        headers,
        featured["id"],
        duration_days=14,
    ).json()

    client.patch(
        f"/admin/promotion-plans/{inactive_plan['id']}/status",
        headers=headers,
        json={"is_active": False},
    )
    client.patch(
        f"/admin/promotion-types/{urgent['id']}/status",
        headers=headers,
        json={"is_active": False},
    )

    public_types = client.get("/promotion-types")
    assert public_types.status_code == 200
    assert [item["id"] for item in public_types.json()] == [featured["id"]]

    public_plans = client.get(f"/promotion-types/{featured['id']}/plans")
    assert public_plans.status_code == 200
    assert [item["id"] for item in public_plans.json()] == [featured_plan["id"]]

    inactive_type_plans = client.get(f"/promotion-types/{urgent['id']}/plans")
    assert inactive_type_plans.status_code == 404


def test_non_admin_cannot_manage_promotion_catalog(client, db_session):
    headers = create_headers(db_session, is_admin=False)

    response = create_type(client, headers)

    assert response.status_code == 403


def test_duplicate_promotion_type_code_returns_conflict(client, db_session):
    headers = create_headers(db_session)

    first = create_type(client, headers)
    duplicate = create_type(client, headers)

    assert first.status_code == 201
    assert duplicate.status_code == 409


def test_missing_promotion_type_and_plan_return_not_found(
    client,
    db_session,
):
    headers = create_headers(db_session)
    missing_id = str(UUID(int=1))

    missing_type_plan = create_plan(client, headers, missing_id)
    assert missing_type_plan.status_code == 404

    missing_plan = client.patch(
        f"/admin/promotion-plans/{missing_id}/status",
        headers=headers,
        json={"is_active": False},
    )
    assert missing_plan.status_code == 404
