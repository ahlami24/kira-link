from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.database import get_db
from app.core.security import create_access_token
from app.main import app
from app.modules.catalogue.models import PropertyCategory, PropertyType
from app.modules.listings.models import Listing
from app.modules.locations.models import Area, Neighborhood, Town
from app.modules.payments import service
from app.modules.payments.models import (
    ContactAccess,
    ContactAccessFeePlan,
    PaymentConfig,
    PaymentOrder,
)
from app.modules.users.models import AuthSession, User


@pytest.fixture
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


def create_user(db_session, name, phone, *, is_admin=False):
    user = User(
        full_name=name,
        phone_number=phone,
        password_hash="test-password-hash",
        is_admin=is_admin,
    )
    db_session.add(user)
    db_session.flush()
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


def create_contact_dependencies(db_session):
    owner = create_user(db_session, "Listing Owner", "+251900000201")
    customer = create_user(db_session, "Customer", "+251900000202")
    admin = create_user(
        db_session,
        "Payment Admin",
        "+251900000203",
        is_admin=True,
    )
    category = PropertyCategory(slug="router-contact-category")
    db_session.add(category)
    db_session.flush()
    property_type = PropertyType(
        category_id=category.id,
        slug="router-contact-property",
    )
    town = Town(slug="router-contact-town")
    db_session.add_all([property_type, town])
    db_session.flush()
    neighborhood = Neighborhood(
        town_id=town.id,
        slug="router-contact-neighborhood",
    )
    db_session.add(neighborhood)
    db_session.flush()
    area = Area(
        neighborhood_id=neighborhood.id,
        slug="router-contact-area",
    )
    db_session.add(area)
    db_session.flush()
    listing = Listing(
        owner_id=owner.id,
        property_type_id=property_type.id,
        area_id=area.id,
        rent_amount=Decimal("5000.00"),
        description="A public listing.",
        lifecycle_status="published",
        availability_status="available",
    )
    db_session.add_all(
        [
            listing,
            PaymentConfig(
                id=1,
                payment_window_hours=24,
                max_payment_attempts=3,
            ),
        ]
    )
    db_session.commit()
    return owner, customer, admin, listing


def create_active_fee_plan(db_session, admin):
    return service.create_contact_access_fee_plan(
        db_session,
        amount=Decimal("79.00"),
        currency="ETB",
        access_duration_days=5,
        admin_id=admin.id,
    )


def create_entitlement(db_session, user, listing, order, *, active=True):
    granted_at = datetime.now(UTC) - (
        timedelta(days=1) if active else timedelta(days=6)
    )
    entitlement = ContactAccess(
        user_id=user.id,
        listing_id=listing.id,
        payment_order_id=order.id,
        granted_at=granted_at,
        expires_at=granted_at + timedelta(days=5),
    )
    db_session.add(entitlement)
    db_session.commit()
    return entitlement


def create_paid_contact_order(db_session, customer, listing, admin):
    plan = db_session.query(ContactAccessFeePlan).filter_by(is_active=True).one()
    order = PaymentOrder(
        listing_id=listing.id,
        purchase_type="listing_contact_access",
        user_id=customer.id,
        fee_plan_id=None,
        contact_access_fee_plan_id=plan.id,
        plan_version=plan.version,
        amount=plan.amount,
        currency=plan.currency,
        validity_days=None,
        access_duration_days=5,
        status="paid",
        expires_at=datetime.now(UTC) + timedelta(hours=24),
    )
    db_session.add(order)
    db_session.commit()
    return order


def test_admin_can_create_version_and_list_contact_access_plans(client, db_session):
    _, _, admin, _ = create_contact_dependencies(db_session)
    headers = auth_headers(db_session, admin)

    first_response = client.post(
        "/admin/contact-access-fee-plans",
        headers=headers,
        json={"amount": "79.00", "currency": "ETB"},
    )
    second_response = client.post(
        "/admin/contact-access-fee-plans",
        headers=headers,
        json={"amount": "99.00", "currency": "USD"},
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 201
    assert first_response.json()["version"] == 1
    assert first_response.json()["access_duration_days"] == 5
    assert first_response.json()["is_active"] is True
    assert second_response.json()["version"] == 2
    assert second_response.json()["access_duration_days"] == 5
    assert second_response.json()["is_active"] is True
    assert second_response.json()["created_by"] == str(admin.id)

    listed = client.get("/admin/contact-access-fee-plans", headers=headers)
    assert [plan["version"] for plan in listed.json()] == [2, 1]
    assert [plan["is_active"] for plan in listed.json()] == [True, False]

    deactivated = client.patch(
        f"/admin/contact-access-fee-plans/{second_response.json()['id']}/status",
        headers=headers,
        json={"is_active": False},
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False


def test_admin_can_create_plan_with_custom_access_duration(client, db_session):
    _, _, admin, _ = create_contact_dependencies(db_session)

    response = client.post(
        "/admin/contact-access-fee-plans",
        headers=auth_headers(db_session, admin),
        json={"amount": "79.00", "access_duration_days": 12},
    )

    assert response.status_code == 201
    assert response.json()["access_duration_days"] == 12


@pytest.mark.parametrize(
    "payload",
    [
        {"amount": "0.00", "currency": "ETB"},
        {"amount": "10.00", "currency": "usd"},
        {"amount": "10.00", "currency": "ET"},
        {"amount": "10.00", "currency": "ETB", "version": 4},
        {"amount": "10.00", "currency": "ETB", "access_duration_days": 0},
        {"amount": "10.00", "currency": "ETB", "access_duration_days": -1},
        {"amount": "10.00", "currency": "ETB", "access_duration_days": 1.5},
        {"amount": "10.00", "currency": "ETB", "access_duration_days": "3"},
    ],
)
def test_contact_access_plan_api_rejects_invalid_terms(
    client,
    db_session,
    payload,
):
    _, _, admin, _ = create_contact_dependencies(db_session)

    response = client.post(
        "/admin/contact-access-fee-plans",
        headers=auth_headers(db_session, admin),
        json=payload,
    )

    assert response.status_code == 422


def test_contact_access_plan_routes_require_admin_authorization(client, db_session):
    _, customer, _, _ = create_contact_dependencies(db_session)

    assert client.get("/admin/contact-access-fee-plans").status_code == 401
    response = client.get(
        "/admin/contact-access-fee-plans",
        headers=auth_headers(db_session, customer),
    )
    assert response.status_code == 403


def test_customer_can_create_contact_access_order_with_plan_snapshot(
    client,
    db_session,
):
    _, customer, admin, listing = create_contact_dependencies(db_session)
    plan = create_active_fee_plan(db_session, admin)

    response = client.post(
        f"/listings/{listing.id}/contact-access/payment-orders",
        headers=auth_headers(db_session, customer),
    )

    assert response.status_code == 201
    order_data = response.json()
    assert order_data["purchase_type"] == "listing_contact_access"
    assert order_data["listing_id"] == str(listing.id)
    assert order_data["user_id"] == str(customer.id)
    assert order_data["fee_plan_id"] is None
    assert order_data["contact_access_fee_plan_id"] == str(plan.id)
    assert order_data["plan_version"] == 1
    assert Decimal(order_data["amount"]) == Decimal("79.00")
    assert order_data["currency"] == "ETB"
    assert order_data["validity_days"] is None
    assert order_data["access_duration_days"] == 5


def test_active_entitlement_prevents_duplicate_order_charge(client, db_session):
    _, customer, admin, listing = create_contact_dependencies(db_session)
    create_active_fee_plan(db_session, admin)
    create_order = client.post(
        f"/listings/{listing.id}/contact-access/payment-orders",
        headers=auth_headers(db_session, customer),
    )
    order = db_session.get(PaymentOrder, UUID(create_order.json()["id"]))
    create_entitlement(db_session, customer, listing, order)

    response = client.post(
        f"/listings/{listing.id}/contact-access/payment-orders",
        headers=auth_headers(db_session, customer),
    )

    assert response.status_code == 409
    assert (
        response.json()["detail"]["message"] == "Contact access is already available."
    )
    assert db_session.query(PaymentOrder).count() == 1


def test_expired_entitlement_allows_new_contact_access_order(client, db_session):
    _, customer, admin, listing = create_contact_dependencies(db_session)
    create_active_fee_plan(db_session, admin)
    first_response = client.post(
        f"/listings/{listing.id}/contact-access/payment-orders",
        headers=auth_headers(db_session, customer),
    )
    old_order = db_session.get(PaymentOrder, UUID(first_response.json()["id"]))
    old_order.status = "paid"
    db_session.commit()
    create_entitlement(db_session, customer, listing, old_order, active=False)

    response = client.post(
        f"/listings/{listing.id}/contact-access/payment-orders",
        headers=auth_headers(db_session, customer),
    )

    assert response.status_code == 201
    assert response.json()["id"] != str(old_order.id)


def test_contact_order_requires_authentication_and_active_plan(client, db_session):
    _, customer, _, listing = create_contact_dependencies(db_session)

    unauthenticated = client.post(
        f"/listings/{listing.id}/contact-access/payment-orders",
    )
    assert unauthenticated.status_code == 401

    no_plan = client.post(
        f"/listings/{listing.id}/contact-access/payment-orders",
        headers=auth_headers(db_session, customer),
    )
    assert no_plan.status_code == 409


def test_contact_order_cannot_be_created_for_own_listing(client, db_session):
    owner, _, admin, listing = create_contact_dependencies(db_session)
    create_active_fee_plan(db_session, admin)

    response = client.post(
        f"/listings/{listing.id}/contact-access/payment-orders",
        headers=auth_headers(db_session, owner),
    )

    assert response.status_code == 403


def test_customer_with_active_entitlement_can_get_owner_contact(client, db_session):
    owner, customer, admin, listing = create_contact_dependencies(db_session)
    create_active_fee_plan(db_session, admin)
    order = create_paid_contact_order(db_session, customer, listing, admin)
    create_entitlement(db_session, customer, listing, order)

    response = client.get(
        f"/listings/{listing.id}/contact",
        headers=auth_headers(db_session, customer),
    )

    assert response.status_code == 200
    assert response.json() == {
        "full_name": owner.full_name,
        "phone_number": owner.phone_number,
    }
    assert "password_hash" not in response.json()
    assert "email" not in response.json()


def test_contact_endpoint_rejects_missing_expired_and_other_customer_access(
    client,
    db_session,
):
    owner, customer, admin, listing = create_contact_dependencies(db_session)
    other_customer = create_user(db_session, "Other Customer", "+251900000204")
    create_active_fee_plan(db_session, admin)
    active_order = create_paid_contact_order(db_session, customer, listing, admin)
    create_entitlement(db_session, customer, listing, active_order)

    no_access = client.get(
        f"/listings/{listing.id}/contact",
        headers=auth_headers(db_session, other_customer),
    )
    assert no_access.status_code == 403

    expired_order = create_paid_contact_order(
        db_session,
        other_customer,
        listing,
        admin,
    )
    create_entitlement(
        db_session,
        other_customer,
        listing,
        expired_order,
        active=False,
    )
    expired = client.get(
        f"/listings/{listing.id}/contact",
        headers=auth_headers(db_session, other_customer),
    )
    assert expired.status_code == 403

    assert client.get(f"/listings/{listing.id}/contact").status_code == 401
    assert owner.phone_number not in no_access.text


def test_obsolete_contact_package_routes_are_removed(client, db_session):
    _, _, admin, _ = create_contact_dependencies(db_session)

    response = client.get(
        "/admin/contact-packages",
        headers=auth_headers(db_session, admin),
    )

    assert response.status_code == 404
