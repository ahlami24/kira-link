from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.core.database import get_db
from app.core.security import create_access_token
from app.main import app
from app.modules.payments.models import ContactPackage, ContactPackagePlan
from app.modules.users.models import User


@pytest.fixture
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


def create_user_headers(db_session, *, is_admin):
    user = User(
        full_name="Contact Package Admin" if is_admin else "Regular User",
        phone_number="+251900000031" if is_admin else "+251900000032",
        password_hash="test-password-hash",
        is_admin=is_admin,
    )
    db_session.add(user)
    db_session.commit()
    return {
        "Authorization": f"Bearer {create_access_token(str(user.id))}",
    }


def package_payload(**overrides):
    payload = {
        "code": "starter",
        "display_name": "Starter",
        "display_order": 1,
    }
    payload.update(overrides)
    return payload


def plan_payload(**overrides):
    payload = {
        "amount": "99.00",
        "currency": "ETB",
        "contact_slots": 5,
        "access_duration_days": 30,
    }
    payload.update(overrides)
    return payload


def test_admin_can_manage_contact_package_and_plan_versions(client, db_session):
    headers = create_user_headers(db_session, is_admin=True)

    package_response = client.post(
        "/admin/contact-packages",
        headers=headers,
        json=package_payload(),
    )

    assert package_response.status_code == 201
    package_data = package_response.json()
    package_id = package_data["id"]
    assert package_data["code"] == "starter"
    assert package_data["created_by"]

    update_response = client.patch(
        f"/admin/contact-packages/{package_id}",
        headers=headers,
        json={"display_name": "Starter Plus", "display_order": 2},
    )
    assert update_response.status_code == 200
    assert update_response.json()["code"] == "starter"
    assert update_response.json()["display_name"] == "Starter Plus"

    plan_response = client.post(
        f"/admin/contact-packages/{package_id}/plans",
        headers=headers,
        json=plan_payload(),
    )
    assert plan_response.status_code == 201
    assert plan_response.json()["version"] == 1
    assert plan_response.json()["is_active"] is True

    second_plan_response = client.post(
        f"/admin/contact-packages/{package_id}/plans",
        headers=headers,
        json=plan_payload(amount="149.00", contact_slots=10),
    )
    assert second_plan_response.status_code == 201
    assert second_plan_response.json()["version"] == 2

    list_packages_response = client.get(
        "/admin/contact-packages",
        headers=headers,
    )
    assert list_packages_response.status_code == 200
    assert [item["id"] for item in list_packages_response.json()] == [package_id]

    list_plans_response = client.get(
        f"/admin/contact-packages/{package_id}/plans",
        headers=headers,
    )
    assert list_plans_response.status_code == 200
    assert [item["version"] for item in list_plans_response.json()] == [2, 1]

    first_plan_id = plan_response.json()["id"]
    activate_response = client.patch(
        f"/admin/contact-package-plans/{first_plan_id}/status",
        headers=headers,
        json={"is_active": True},
    )
    assert activate_response.status_code == 200
    assert activate_response.json()["is_active"] is True

    package = db_session.get(ContactPackage, UUID(package_id))
    first_plan = db_session.get(ContactPackagePlan, UUID(first_plan_id))
    second_plan = db_session.get(
        ContactPackagePlan,
        UUID(second_plan_response.json()["id"]),
    )
    assert package.display_name == "Starter Plus"
    assert first_plan.amount == Decimal("99.00")
    assert second_plan.is_active is False


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"code": "INVALID CODE", "display_name": "Starter"},
        {"code": "starter", "display_name": "   "},
        {"code": "starter", "display_name": "Starter", "display_order": -1},
        {
            "code": "starter",
            "display_name": "Starter",
            "unexpected": True,
        },
    ],
)
def test_invalid_contact_package_payload_is_rejected(client, db_session, payload):
    headers = create_user_headers(db_session, is_admin=True)

    response = client.post(
        "/admin/contact-packages",
        headers=headers,
        json=payload,
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        {"amount": "0.00", "contact_slots": 5, "access_duration_days": 30},
        {
            "amount": "10.00",
            "currency": "usd",
            "contact_slots": 5,
            "access_duration_days": 30,
        },
        {"amount": "10.00", "contact_slots": 0, "access_duration_days": 30},
        {"amount": "10.00", "contact_slots": 5, "access_duration_days": 0},
        {
            "amount": "10.00",
            "contact_slots": 5,
            "access_duration_days": 30,
            "version": 4,
        },
    ],
)
def test_invalid_contact_package_plan_payload_is_rejected(
    client,
    db_session,
    payload,
):
    headers = create_user_headers(db_session, is_admin=True)
    package_response = client.post(
        "/admin/contact-packages",
        headers=headers,
        json=package_payload(),
    )
    package_id = package_response.json()["id"]

    response = client.post(
        f"/admin/contact-packages/{package_id}/plans",
        headers=headers,
        json=payload,
    )

    assert response.status_code == 422


def test_package_routes_enforce_admin_authorization(client, db_session):
    package_payload_response = package_payload()

    unauthenticated_response = client.get("/admin/contact-packages")
    assert unauthenticated_response.status_code == 401

    headers = create_user_headers(db_session, is_admin=False)
    response = client.post(
        "/admin/contact-packages",
        headers=headers,
        json=package_payload_response,
    )
    assert response.status_code == 403

    response = client.get("/admin/contact-packages", headers=headers)
    assert response.status_code == 403


def test_contact_package_routes_return_conflict_and_not_found(client, db_session):
    headers = create_user_headers(db_session, is_admin=True)
    first_response = client.post(
        "/admin/contact-packages",
        headers=headers,
        json=package_payload(),
    )
    assert first_response.status_code == 201

    duplicate_response = client.post(
        "/admin/contact-packages",
        headers=headers,
        json=package_payload(),
    )
    assert duplicate_response.status_code == 409

    missing_package = client.post(
        "/admin/contact-packages/00000000-0000-0000-0000-000000000001/plans",
        headers=headers,
        json=plan_payload(),
    )
    assert missing_package.status_code == 404

    missing_plan = client.patch(
        "/admin/contact-package-plans/00000000-0000-0000-0000-000000000001/status",
        headers=headers,
        json={"is_active": False},
    )
    assert missing_plan.status_code == 404


def test_package_update_requires_at_least_one_field(client, db_session):
    headers = create_user_headers(db_session, is_admin=True)
    package_response = client.post(
        "/admin/contact-packages",
        headers=headers,
        json=package_payload(),
    )

    response = client.patch(
        f"/admin/contact-packages/{package_response.json()['id']}",
        headers=headers,
        json={},
    )

    assert response.status_code == 422
