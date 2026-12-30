from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import settings
from app.core.database import get_db
from app.core.security import create_access_token
from app.main import app
from app.modules.catalogue.models import PropertyCategory, PropertyType
from app.modules.locations.models import Town
from app.modules.payments.models import ListingFeePlan
from app.modules.users.models import AuthSession, User


@pytest.fixture
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


def create_user_headers(db_session, user):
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


def create_admin_headers(db_session):
    admin = User(
        full_name="Fee Plan Admin",
        phone_number="+251911000099",
        password_hash="test-password-hash",
        is_admin=True,
    )
    db_session.add(admin)
    db_session.commit()

    return create_user_headers(db_session, admin)


def create_property_type(db_session, is_active=True):
    category = PropertyCategory(
        slug="residential",
        is_active=True,
    )
    db_session.add(category)
    db_session.flush()

    property_type = PropertyType(
        category_id=category.id,
        slug="room",
        is_active=is_active,
    )
    db_session.add(property_type)
    db_session.commit()

    return property_type


def fee_plan_payload(property_type, **overrides):
    payload = {
        "property_type_id": str(property_type.id),
        "amount": "100.00",
        "currency": "ETB",
        "validity_days": 30,
    }
    payload.update(overrides)
    return payload


def test_admin_can_create_listing_fee_plan(client, db_session):
    headers = create_admin_headers(db_session)
    property_type = create_property_type(db_session)

    response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json=fee_plan_payload(property_type),
    )

    assert response.status_code == 201

    data = response.json()

    assert data["property_type_id"] == str(property_type.id)
    assert data["version"] == 1
    assert Decimal(data["amount"]) == Decimal("100.00")
    assert data["currency"] == "ETB"
    assert data["validity_days"] == 30
    assert data["is_active"] is True

    plan = db_session.scalar(
        select(ListingFeePlan).where(ListingFeePlan.id == UUID(data["id"]))
    )

    assert plan is not None
    assert plan.version == 1
    assert plan.is_active is True
    assert data["town_id"] is None


def test_admin_can_create_town_specific_listing_fee_plan(client, db_session):
    headers = create_admin_headers(db_session)
    property_type = create_property_type(db_session)
    town = Town(slug="shashamane")
    db_session.add(town)
    db_session.commit()

    response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json=fee_plan_payload(property_type, town_id=str(town.id)),
    )

    assert response.status_code == 201
    assert response.json()["town_id"] == str(town.id)
    plan = db_session.get(ListingFeePlan, UUID(response.json()["id"]))
    assert plan.town_id == town.id


def test_listing_fee_plan_list_filters_town_and_explicit_global_scope(
    client,
    db_session,
):
    headers = create_admin_headers(db_session)
    property_type = create_property_type(db_session)
    first_town = Town(slug="shashamane")
    second_town = Town(slug="adama")
    db_session.add_all([first_town, second_town])
    db_session.commit()

    global_response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json=fee_plan_payload(property_type),
    )
    first_town_response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json=fee_plan_payload(property_type, town_id=str(first_town.id)),
    )
    second_town_response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json=fee_plan_payload(property_type, town_id=str(second_town.id)),
    )
    assert global_response.status_code == 201
    assert first_town_response.status_code == 201
    assert second_town_response.status_code == 201

    all_plans = client.get(
        "/admin/listing-fee-plans",
        headers=headers,
        params={"property_type_id": str(property_type.id)},
    )
    first_town_plans = client.get(
        "/admin/listing-fee-plans",
        headers=headers,
        params={"town_id": str(first_town.id)},
    )
    global_plans = client.get(
        "/admin/listing-fee-plans",
        headers=headers,
        params={"global_only": "true"},
    )

    assert all_plans.status_code == 200
    assert {plan["town_id"] for plan in all_plans.json()} == {
        None,
        str(first_town.id),
        str(second_town.id),
    }
    assert first_town_plans.status_code == 200
    assert [plan["town_id"] for plan in first_town_plans.json()] == [str(first_town.id)]
    assert global_plans.status_code == 200
    assert [plan["town_id"] for plan in global_plans.json()] == [None]


def test_listing_fee_plan_list_rejects_town_and_global_filters_together(
    client,
    db_session,
):
    headers = create_admin_headers(db_session)
    town = Town(slug="shashamane")
    db_session.add(town)
    db_session.commit()

    response = client.get(
        "/admin/listing-fee-plans",
        headers=headers,
        params={"town_id": str(town.id), "global_only": "true"},
    )

    assert response.status_code == 422


def test_admin_cannot_create_plan_for_missing_or_inactive_town(
    client,
    db_session,
):
    headers = create_admin_headers(db_session)
    property_type = create_property_type(db_session)
    missing_town_id = UUID("00000000-0000-0000-0000-000000000001")

    missing_response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json=fee_plan_payload(property_type, town_id=str(missing_town_id)),
    )
    assert missing_response.status_code == 404
    assert missing_response.json()["detail"] == "Town not found."

    inactive_town = Town(slug="inactive-town", is_active=False)
    db_session.add(inactive_town)
    db_session.commit()

    inactive_response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json=fee_plan_payload(property_type, town_id=str(inactive_town.id)),
    )
    assert inactive_response.status_code == 400
    assert inactive_response.json()["detail"] == (
        "Cannot create a fee plan for an inactive town."
    )


def test_admin_can_create_zero_fee_plan(client, db_session):
    headers = create_admin_headers(db_session)
    property_type = create_property_type(db_session)

    response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json=fee_plan_payload(property_type, amount="0.00"),
    )

    assert response.status_code == 201

    data = response.json()
    assert Decimal(data["amount"]) == Decimal("0.00")
    assert data["version"] == 1
    assert data["is_active"] is True

    plan = db_session.get(ListingFeePlan, UUID(data["id"]))
    assert plan.amount == Decimal("0.00")


def test_creating_new_plan_increments_version_and_deactivates_previous(
    client,
    db_session,
):
    headers = create_admin_headers(db_session)
    property_type = create_property_type(db_session)

    first_response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json=fee_plan_payload(property_type),
    )
    assert first_response.status_code == 201

    second_response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json=fee_plan_payload(
            property_type,
            amount="150.00",
            validity_days=60,
        ),
    )

    assert second_response.status_code == 201

    first_plan = db_session.get(
        ListingFeePlan,
        UUID(first_response.json()["id"]),
    )
    second_data = second_response.json()

    assert second_data["version"] == 2
    assert Decimal(second_data["amount"]) == Decimal("150.00")
    assert second_data["validity_days"] == 60
    assert second_data["is_active"] is True

    assert first_plan.is_active is False


def test_non_admin_cannot_create_listing_fee_plan(client, db_session):
    user = User(
        full_name="Regular User",
        phone_number="+251911000088",
        password_hash="test-password-hash",
        is_admin=False,
    )
    db_session.add(user)
    db_session.commit()

    headers = create_user_headers(db_session, user)
    property_type = create_property_type(db_session)

    response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json=fee_plan_payload(property_type),
    )

    assert response.status_code == 403


def test_unauthenticated_user_cannot_create_listing_fee_plan(
    client,
    db_session,
):
    property_type = create_property_type(db_session)

    response = client.post(
        "/admin/listing-fee-plans",
        json=fee_plan_payload(property_type),
    )

    assert response.status_code == 401


def test_admin_cannot_create_plan_for_inactive_property_type(
    client,
    db_session,
):
    headers = create_admin_headers(db_session)
    property_type = create_property_type(db_session, is_active=False)

    response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json=fee_plan_payload(property_type),
    )

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "Cannot create a fee plan for an inactive property type."
    )


def test_admin_cannot_create_plan_for_unknown_property_type(
    client,
    db_session,
):
    headers = create_admin_headers(db_session)

    response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json={
            "property_type_id": "00000000-0000-0000-0000-000000000001",
            "amount": "100.00",
            "currency": "ETB",
            "validity_days": 30,
        },
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Property type not found."


@pytest.mark.parametrize(
    "overrides",
    [
        {"amount": "-10.00"},
        {"validity_days": 0},
        {"validity_days": -5},
        {"currency": "ET"},
        {"currency": "usd"},
        {"version": 99},
        {"is_active": False},
        {"created_by": "00000000-0000-0000-0000-000000000001"},
    ],
)
def test_invalid_fee_plan_payload_is_rejected(
    client,
    db_session,
    overrides,
):
    headers = create_admin_headers(db_session)
    property_type = create_property_type(db_session)

    response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json=fee_plan_payload(property_type, **overrides),
    )

    assert response.status_code == 422


def test_admin_can_list_all_listing_fee_plan_versions(
    client,
    db_session,
):
    headers = create_admin_headers(db_session)
    property_type = create_property_type(db_session)

    admin = db_session.scalar(select(User).where(User.is_admin.is_(True)))
    admin_id = admin.id

    first = ListingFeePlan(
        property_type_id=property_type.id,
        version=1,
        amount=Decimal("100.00"),
        currency="ETB",
        validity_days=30,
        is_active=False,
        created_by=admin_id,
    )

    second = ListingFeePlan(
        property_type_id=property_type.id,
        version=2,
        amount=Decimal("150.00"),
        currency="ETB",
        validity_days=60,
        is_active=True,
        created_by=admin_id,
    )

    db_session.add_all([first, second])
    db_session.commit()

    response = client.get(
        "/admin/listing-fee-plans",
        headers=headers,
    )

    assert response.status_code == 200
    data = response.json()

    assert len(data) == 2
    assert {item["version"] for item in data} == {1, 2}


def test_admin_can_filter_listing_fee_plans_by_property_type(
    client,
    db_session,
):
    headers = create_admin_headers(db_session)
    property_type = create_property_type(db_session)

    admin = db_session.scalar(select(User).where(User.is_admin.is_(True)))
    admin_id = admin.id

    other_category = PropertyCategory(slug="commercial")
    db_session.add(other_category)
    db_session.flush()

    other_type = PropertyType(
        category_id=other_category.id,
        slug="shop",
        is_active=True,
    )
    db_session.add(other_type)
    db_session.commit()

    for property_type_item in [property_type, other_type]:
        db_session.add(
            ListingFeePlan(
                property_type_id=property_type_item.id,
                version=1,
                amount=Decimal("100.00"),
                currency="ETB",
                validity_days=30,
                is_active=True,
                created_by=admin_id,
            )
        )

    db_session.commit()

    response = client.get(
        "/admin/listing-fee-plans",
        headers=headers,
        params={"property_type_id": str(property_type.id)},
    )

    assert response.status_code == 200
    data = response.json()

    assert len(data) == 1
    assert data[0]["property_type_id"] == str(property_type.id)


def test_admin_can_filter_listing_fee_plans_by_active_status(
    client,
    db_session,
):
    headers = create_admin_headers(db_session)
    property_type = create_property_type(db_session)

    admin = db_session.scalar(select(User).where(User.is_admin.is_(True)))
    admin_id = admin.id

    db_session.add_all(
        [
            ListingFeePlan(
                property_type_id=property_type.id,
                version=1,
                amount=Decimal("100.00"),
                currency="ETB",
                validity_days=30,
                is_active=False,
                created_by=admin_id,
            ),
            ListingFeePlan(
                property_type_id=property_type.id,
                version=2,
                amount=Decimal("150.00"),
                currency="ETB",
                validity_days=60,
                is_active=True,
                created_by=admin_id,
            ),
        ]
    )
    db_session.commit()

    response = client.get(
        "/admin/listing-fee-plans",
        headers=headers,
        params={"is_active": "true"},
    )

    assert response.status_code == 200
    data = response.json()

    assert len(data) == 1
    assert data[0]["version"] == 2
    assert data[0]["is_active"] is True


def test_non_admin_cannot_list_listing_fee_plans(client, db_session):
    user = User(
        full_name="Regular User",
        phone_number="+251911000088",
        password_hash="test-password-hash",
        is_admin=False,
    )
    db_session.add(user)
    db_session.commit()

    headers = create_user_headers(db_session, user)

    response = client.get(
        "/admin/listing-fee-plans",
        headers=headers,
    )

    assert response.status_code == 403


def test_admin_can_get_listing_fee_plan(client, db_session):
    headers = create_admin_headers(db_session)
    property_type = create_property_type(db_session)

    create_response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json=fee_plan_payload(property_type),
    )
    assert create_response.status_code == 201

    plan_id = create_response.json()["id"]

    response = client.get(
        f"/admin/listing-fee-plans/{plan_id}",
        headers=headers,
    )

    assert response.status_code == 200

    data = response.json()
    assert data["id"] == plan_id
    assert data["property_type_id"] == str(property_type.id)
    assert data["version"] == 1
    assert Decimal(data["amount"]) == Decimal("100.00")
    assert data["currency"] == "ETB"
    assert data["validity_days"] == 30
    assert data["is_active"] is True


def test_admin_cannot_get_unknown_listing_fee_plan(client, db_session):
    headers = create_admin_headers(db_session)

    response = client.get(
        "/admin/listing-fee-plans/00000000-0000-0000-0000-000000000001",
        headers=headers,
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Listing fee plan not found."


def test_non_admin_cannot_get_listing_fee_plan(client, db_session):
    user = User(
        full_name="Regular User",
        phone_number="+251911000088",
        password_hash="test-password-hash",
        is_admin=False,
    )
    db_session.add(user)
    db_session.commit()

    headers = create_user_headers(db_session, user)

    response = client.get(
        "/admin/listing-fee-plans/00000000-0000-0000-0000-000000000001",
        headers=headers,
    )

    assert response.status_code == 403


def test_unauthenticated_user_cannot_get_listing_fee_plan(
    client,
    db_session,
):
    response = client.get(
        "/admin/listing-fee-plans/00000000-0000-0000-0000-000000000001",
    )

    assert response.status_code == 401


def test_admin_can_deactivate_active_listing_fee_plan(client, db_session):
    headers = create_admin_headers(db_session)
    property_type = create_property_type(db_session)

    create_response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json=fee_plan_payload(property_type),
    )
    plan_id = create_response.json()["id"]

    response = client.patch(
        f"/admin/listing-fee-plans/{plan_id}/status",
        headers=headers,
        json={"is_active": False},
    )

    assert response.status_code == 200
    assert response.json()["is_active"] is False

    plan = db_session.get(ListingFeePlan, UUID(plan_id))
    assert plan.is_active is False


def test_admin_can_reactivate_historical_fee_plan(client, db_session):
    headers = create_admin_headers(db_session)
    property_type = create_property_type(db_session)

    first_response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json=fee_plan_payload(property_type),
    )
    first_id = first_response.json()["id"]

    second_response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json=fee_plan_payload(property_type, amount="150.00"),
    )
    second_id = second_response.json()["id"]

    response = client.patch(
        f"/admin/listing-fee-plans/{first_id}/status",
        headers=headers,
        json={"is_active": True},
    )

    assert response.status_code == 200
    assert response.json()["is_active"] is True

    first_plan = db_session.get(ListingFeePlan, UUID(first_id))
    second_plan = db_session.get(ListingFeePlan, UUID(second_id))

    assert first_plan.is_active is True
    assert second_plan.is_active is False

    # Reactivating an older version must not change its terms.
    assert first_plan.version == 1
    assert first_plan.amount == Decimal("100.00")


def test_admin_can_activate_already_active_fee_plan(client, db_session):
    headers = create_admin_headers(db_session)
    property_type = create_property_type(db_session)

    create_response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json=fee_plan_payload(property_type),
    )
    plan_id = create_response.json()["id"]

    response = client.patch(
        f"/admin/listing-fee-plans/{plan_id}/status",
        headers=headers,
        json={"is_active": True},
    )

    assert response.status_code == 200
    assert response.json()["is_active"] is True


def test_admin_cannot_update_unknown_listing_fee_plan_status(
    client,
    db_session,
):
    headers = create_admin_headers(db_session)

    response = client.patch(
        "/admin/listing-fee-plans/00000000-0000-0000-0000-000000000001/status",
        headers=headers,
        json={"is_active": True},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Listing fee plan not found."


def test_non_admin_cannot_update_listing_fee_plan_status(
    client,
    db_session,
):
    user = User(
        full_name="Regular User",
        phone_number="+251911000088",
        password_hash="test-password-hash",
        is_admin=False,
    )
    db_session.add(user)
    db_session.commit()

    headers = create_user_headers(db_session, user)

    response = client.patch(
        "/admin/listing-fee-plans/00000000-0000-0000-0000-000000000001/status",
        headers=headers,
        json={"is_active": True},
    )

    assert response.status_code == 403


def test_unauthenticated_user_cannot_update_listing_fee_plan_status(
    client,
    db_session,
):
    response = client.patch(
        "/admin/listing-fee-plans/00000000-0000-0000-0000-000000000001/status",
        json={"is_active": True},
    )

    assert response.status_code == 401


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"is_active": "yes"},
        {"is_active": 1},
        {"is_active": True, "amount": "200.00"},
    ],
)
def test_invalid_listing_fee_plan_status_payload_is_rejected(
    client,
    db_session,
    payload,
):
    headers = create_admin_headers(db_session)

    response = client.patch(
        "/admin/listing-fee-plans/00000000-0000-0000-0000-000000000001/status",
        headers=headers,
        json=payload,
    )

    assert response.status_code == 422


def test_admin_cannot_activate_fee_plan_for_inactive_property_type(
    client,
    db_session,
):
    headers = create_admin_headers(db_session)
    property_type = create_property_type(db_session)

    create_response = client.post(
        "/admin/listing-fee-plans",
        headers=headers,
        json=fee_plan_payload(property_type),
    )
    assert create_response.status_code == 201

    plan_id = create_response.json()["id"]

    # Deactivate the fee plan while its property type is still active.
    deactivate_response = client.patch(
        f"/admin/listing-fee-plans/{plan_id}/status",
        headers=headers,
        json={"is_active": False},
    )
    assert deactivate_response.status_code == 200

    # Now deactivate the property type.
    property_type.is_active = False
    db_session.commit()

    # Attempt to reactivate the fee plan.
    response = client.patch(
        f"/admin/listing-fee-plans/{plan_id}/status",
        headers=headers,
        json={"is_active": True},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "Cannot activate a fee plan for an inactive property type."
    )

    plan = db_session.get(ListingFeePlan, UUID(plan_id))
    assert plan.is_active is False
