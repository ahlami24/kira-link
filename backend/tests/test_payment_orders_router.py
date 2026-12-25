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
from app.modules.listings.models import Listing
from app.modules.locations.models import Area, Neighborhood, Town
from app.modules.payments.models import (
    ListingFeePlan,
    PaymentConfig,
    PaymentOrder,
)
from app.modules.promotions.models import PromotionPlan, PromotionType
from app.modules.users.models import AuthSession, User


@pytest.fixture
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


def create_user(db_session, phone_number):
    user = User(
        full_name="Test Owner",
        phone_number=phone_number,
        password_hash="test-password-hash",
    )
    db_session.add(user)
    db_session.flush()
    return user


def auth_headers(db_session, user):
    auth_session = AuthSession(
        user_id=user.id,
        expires_at=datetime.now(UTC)
        + timedelta(days=settings.AUTH_SESSION_EXPIRE_DAYS),
    )
    db_session.add(auth_session)
    db_session.flush()

    return {
        "Authorization": (
            f"Bearer {create_access_token(str(user.id), str(auth_session.id))}"
        ),
    }


def create_payment_dependencies(db_session):
    user = create_user(db_session, "+251900000001")

    category = PropertyCategory(slug="residential")
    db_session.add(category)
    db_session.flush()

    property_type = PropertyType(
        category_id=category.id,
        slug="room",
    )
    db_session.add(property_type)
    db_session.flush()

    plan = ListingFeePlan(
        property_type_id=property_type.id,
        version=1,
        amount=Decimal("100.00"),
        currency="ETB",
        validity_days=30,
        is_active=True,
        created_by=user.id,
    )
    db_session.add(plan)

    payment_config = PaymentConfig(
        id=1,
        payment_window_hours=24,
        max_payment_attempts=3,
    )
    db_session.add(payment_config)

    town = Town(slug="adama")
    db_session.add(town)
    db_session.flush()

    neighborhood = Neighborhood(
        town_id=town.id,
        slug="central",
    )
    db_session.add(neighborhood)
    db_session.flush()

    area = Area(
        neighborhood_id=neighborhood.id,
        slug="test-area",
    )
    db_session.add(area)
    db_session.flush()

    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        rent_amount=Decimal("5000.00"),
        description="Test listing",
        lifecycle_status="approved_unpaid",
    )
    db_session.add(listing)
    db_session.commit()

    return user, listing


def test_owner_can_create_payment_order(client, db_session):
    user, listing = create_payment_dependencies(db_session)

    response = client.post(
        "/payment-orders",
        headers=auth_headers(db_session, user),
        json={"listing_id": str(listing.id)},
    )

    assert response.status_code == 201

    data = response.json()

    assert data["listing_id"] == str(listing.id)
    assert data["user_id"] == str(user.id)
    assert data["status"] == "awaiting_payment"
    assert Decimal(data["amount"]) == Decimal("100.00")
    assert data["currency"] == "ETB"
    assert data["validity_days"] == 30

    order = db_session.scalar(
        select(PaymentOrder).where(PaymentOrder.id == UUID(data["id"]))
    )

    assert order is not None
    assert order.listing_id == listing.id
    assert order.user_id == user.id


def test_unauthenticated_user_cannot_create_payment_order(
    client,
    db_session,
):
    _, listing = create_payment_dependencies(db_session)

    response = client.post(
        "/payment-orders",
        json={"listing_id": str(listing.id)},
    )

    assert response.status_code == 401


def test_another_user_cannot_create_payment_order(
    client,
    db_session,
):
    _, listing = create_payment_dependencies(db_session)

    another_user = create_user(
        db_session,
        "+251900000002",
    )
    db_session.commit()

    response = client.post(
        "/payment-orders",
        headers=auth_headers(db_session, another_user),
        json={"listing_id": str(listing.id)},
    )

    assert response.status_code == 403


def test_cannot_create_payment_order_for_ineligible_listing(
    client,
    db_session,
):
    user, listing = create_payment_dependencies(db_session)

    listing.lifecycle_status = "pending_review"
    db_session.commit()

    response = client.post(
        "/payment-orders",
        headers=auth_headers(db_session, user),
        json={"listing_id": str(listing.id)},
    )

    assert response.status_code == 409


@pytest.mark.parametrize(
    "extra_field",
    [
        {"user_id": "00000000-0000-0000-0000-000000000001"},
        {"amount": "1.00"},
        {"fee_plan_id": "00000000-0000-0000-0000-000000000001"},
        {"status": "paid"},
    ],
)
def test_payment_order_rejects_client_controlled_fields(
    client,
    db_session,
    extra_field,
):
    user, listing = create_payment_dependencies(db_session)

    payload = {"listing_id": str(listing.id)}
    payload.update(extra_field)

    response = client.post(
        "/payment-orders",
        headers=auth_headers(db_session, user),
        json=payload,
    )

    assert response.status_code == 422


def create_promotion_dependencies(db_session):
    user, listing = create_payment_dependencies(db_session)
    listing.lifecycle_status = "published"

    promotion_type = PromotionType(
        code="featured",
        display_name="Featured",
        description="Featured listing promotion.",
        display_order=1,
        created_by=user.id,
    )
    db_session.add(promotion_type)
    db_session.flush()

    plan = PromotionPlan(
        promotion_type_id=promotion_type.id,
        version=1,
        duration_days=7,
        amount=Decimal("50.00"),
        currency="ETB",
        is_active=True,
        created_by=user.id,
    )
    db_session.add(plan)
    db_session.commit()

    return user, listing, plan


def test_owner_can_create_promotion_payment_order(client, db_session):
    user, listing, plan = create_promotion_dependencies(db_session)

    response = client.post(
        f"/listings/{listing.id}/promotion/payment-orders",
        headers=auth_headers(db_session, user),
        json={"promotion_plan_id": str(plan.id)},
    )

    assert response.status_code == 201

    data = response.json()

    assert data["listing_id"] == str(listing.id)
    assert data["user_id"] == str(user.id)
    assert data["purchase_type"] == "listing_promotion"
    assert data["promotion_plan_id"] == str(plan.id)
    assert data["promotion_duration_days"] == 7
    assert data["plan_version"] == 1
    assert Decimal(data["amount"]) == Decimal("50.00")
    assert data["currency"] == "ETB"
    assert data["status"] == "awaiting_payment"


def test_unauthenticated_user_cannot_create_promotion_payment_order(
    client,
    db_session,
):
    _, listing, plan = create_promotion_dependencies(db_session)

    response = client.post(
        f"/listings/{listing.id}/promotion/payment-orders",
        json={"promotion_plan_id": str(plan.id)},
    )

    assert response.status_code == 401


def test_another_user_cannot_create_promotion_payment_order(
    client,
    db_session,
):
    _, listing, plan = create_promotion_dependencies(db_session)

    another_user = create_user(db_session, "+251900000002")
    db_session.commit()

    response = client.post(
        f"/listings/{listing.id}/promotion/payment-orders",
        headers=auth_headers(db_session, another_user),
        json={"promotion_plan_id": str(plan.id)},
    )

    assert response.status_code == 403


@pytest.mark.parametrize(
    "extra_field",
    [
        {"amount": "1.00"},
        {"currency": "USD"},
        {"status": "paid"},
    ],
)
def test_promotion_order_rejects_client_controlled_fields(
    client,
    db_session,
    extra_field,
):
    user, listing, plan = create_promotion_dependencies(db_session)

    payload = {"promotion_plan_id": str(plan.id)}
    payload.update(extra_field)

    response = client.post(
        f"/listings/{listing.id}/promotion/payment-orders",
        headers=auth_headers(db_session, user),
        json=payload,
    )

    assert response.status_code == 422
