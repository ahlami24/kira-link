from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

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
    PaymentAttempt,
    PaymentConfig,
    PaymentMethod,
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
        admin_mfa_verified_at=datetime.now(UTC) if user.is_admin else None,
    )
    db_session.add(auth_session)
    db_session.flush()

    return {
        "Authorization": (
            f"Bearer {create_access_token(str(user.id), str(auth_session.id))}"
        ),
    }


def submit_attempt(client, db_session, order, method, user):
    return client.post(
        f"/payment-orders/{order.id}/attempts",
        headers=auth_headers(db_session, user),
        json={
            "payment_method_id": str(method.id),
            "transaction_reference": "TXN-12345",
            "claimed_amount": "100.00",
            "payer_name": "Test User",
            "payer_phone": "+251911000000",
        },
    )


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

    config = PaymentConfig(
        id=1,
        payment_window_hours=24,
        max_payment_attempts=3,
    )
    db_session.add(config)

    method = PaymentMethod(
        name="Telebirr",
        code="telebirr",
        instructions="Send payment to the provided account.",
        is_active=True,
        created_by=user.id,
    )
    db_session.add(method)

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
    db_session.flush()

    order = PaymentOrder(
        listing_id=listing.id,
        user_id=user.id,
        fee_plan_id=plan.id,
        plan_version=plan.version,
        amount=plan.amount,
        currency=plan.currency,
        validity_days=plan.validity_days,
        status="awaiting_payment",
        expires_at=datetime.now(UTC) + timedelta(hours=24),
    )
    db_session.add(order)
    db_session.commit()

    return user, order, method


def test_customer_can_submit_payment_attempt(client, db_session):
    user, order, method = create_payment_dependencies(db_session)

    response = client.post(
        f"/payment-orders/{order.id}/attempts",
        headers=auth_headers(db_session, user),
        json={
            "payment_method_id": str(method.id),
            "transaction_reference": "TXN-12345",
            "claimed_amount": "100.00",
            "payer_name": "Test User",
            "payer_phone": "+251911000000",
        },
    )

    assert response.status_code == 201

    data = response.json()

    assert data["payment_order_id"] == str(order.id)
    assert data["payment_method_id"] == str(method.id)
    assert data["transaction_reference"] == "TXN-12345"
    assert Decimal(data["claimed_amount"]) == Decimal("100.00")
    assert data["currency"] == "ETB"
    assert data["payer_name"] == "Test User"
    assert data["payer_phone"] == "+251911000000"
    assert data["status"] == "pending"

    attempt = db_session.scalar(
        select(PaymentAttempt).where(PaymentAttempt.id == UUID(data["id"]))
    )

    assert attempt is not None
    assert attempt.payment_order_id == order.id
    assert attempt.status == "pending"

    db_session.refresh(order)
    assert order.status == "payment_submitted"


def test_unauthenticated_customer_cannot_submit_attempt(client, db_session):
    _, order, method = create_payment_dependencies(db_session)

    response = client.post(
        f"/payment-orders/{order.id}/attempts",
        json={
            "payment_method_id": str(method.id),
            "transaction_reference": "TXN-12345",
            "claimed_amount": "100.00",
            "payer_phone": "+251911000000",
        },
    )

    assert response.status_code == 401


def test_customer_cannot_submit_attempt_for_another_users_order(client, db_session):
    _, order, method = create_payment_dependencies(db_session)
    another_user = create_user(db_session, "+251900000002")
    db_session.commit()

    response = submit_attempt(client, db_session, order, method, another_user)

    assert response.status_code == 403


def test_customer_cannot_submit_attempt_for_nonexistent_order(client, db_session):
    user, _, method = create_payment_dependencies(db_session)

    response = client.post(
        f"/payment-orders/{uuid4()}/attempts",
        headers=auth_headers(db_session, user),
        json={
            "payment_method_id": str(method.id),
            "transaction_reference": "TXN-12345",
            "claimed_amount": "100.00",
            "payer_phone": "+251911000000",
        },
    )

    assert response.status_code == 404


def test_customer_cannot_use_inactive_payment_method(client, db_session):
    user, order, method = create_payment_dependencies(db_session)

    method.is_active = False
    db_session.commit()

    response = submit_attempt(client, db_session, order, method, user)

    assert response.status_code == 409


def test_customer_cannot_submit_second_pending_attempt(client, db_session):
    user, order, method = create_payment_dependencies(db_session)

    first_response = submit_attempt(client, db_session, order, method, user)
    assert first_response.status_code == 201

    second_response = submit_attempt(client, db_session, order, method, user)

    assert second_response.status_code == 409


def test_customer_cannot_reuse_active_transaction_reference(client, db_session):
    user, order, method = create_payment_dependencies(db_session)

    first_response = submit_attempt(client, db_session, order, method, user)
    assert first_response.status_code == 201

    second_order = PaymentOrder(
        listing_id=order.listing_id,
        user_id=user.id,
        fee_plan_id=order.fee_plan_id,
        plan_version=order.plan_version,
        amount=order.amount,
        currency=order.currency,
        validity_days=order.validity_days,
        status="awaiting_payment",
        expires_at=datetime.now(UTC) + timedelta(hours=24),
    )
    db_session.add(second_order)
    db_session.commit()

    response = client.post(
        f"/payment-orders/{second_order.id}/attempts",
        headers=auth_headers(db_session, user),
        json={
            "payment_method_id": str(method.id),
            "transaction_reference": " txn-12345 ",
            "claimed_amount": "100.00",
            "payer_phone": "+251911000000",
        },
    )

    assert response.status_code == 409


def test_customer_cannot_use_nonexistent_payment_method(client, db_session):
    user, order, _ = create_payment_dependencies(db_session)

    response = client.post(
        f"/payment-orders/{order.id}/attempts",
        headers=auth_headers(db_session, user),
        json={
            "payment_method_id": str(uuid4()),
            "transaction_reference": "TXN-12345",
            "claimed_amount": "100.00",
            "payer_phone": "+251911000000",
        },
    )

    assert response.status_code == 404


def test_customer_cannot_submit_attempt_for_expired_order(client, db_session):
    user, order, method = create_payment_dependencies(db_session)

    order.expires_at = datetime.now(UTC) - timedelta(hours=1)
    db_session.commit()

    response = submit_attempt(client, db_session, order, method, user)

    assert response.status_code == 409


def test_customer_cannot_exceed_payment_attempt_limit(client, db_session):
    user, order, method = create_payment_dependencies(db_session)

    config = db_session.get(PaymentConfig, 1)
    config.max_payment_attempts = 1
    db_session.commit()

    first_response = submit_attempt(client, db_session, order, method, user)
    assert first_response.status_code == 201

    attempt = db_session.scalar(
        select(PaymentAttempt).where(PaymentAttempt.payment_order_id == order.id)
    )
    attempt.status = "rejected"

    db_session.refresh(order)
    order.status = "awaiting_payment"
    db_session.commit()

    second_response = submit_attempt(client, db_session, order, method, user)

    assert second_response.status_code == 409


def create_promotion_dependencies(db_session):
    user, base_order, method = create_payment_dependencies(db_session)
    listing = db_session.get(Listing, base_order.listing_id)
    listing.lifecycle_status = "published"

    promotion_type = PromotionType(
        code="featured",
        display_name="Featured",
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
        created_by=user.id,
    )
    db_session.add(plan)
    db_session.commit()

    return user, listing, plan, method


def test_customer_can_submit_promotion_payment_attempt(client, db_session):
    user, listing, plan, method = create_promotion_dependencies(db_session)

    order = PaymentOrder(
        listing_id=listing.id,
        user_id=user.id,
        purchase_type="listing_promotion",
        promotion_plan_id=plan.id,
        plan_version=plan.version,
        promotion_duration_days=plan.duration_days,
        amount=plan.amount,
        currency=plan.currency,
        status="awaiting_payment",
        expires_at=datetime.now(UTC) + timedelta(hours=24),
    )
    db_session.add(order)
    db_session.flush()

    db_session.commit()

    response = client.post(
        f"/payment-orders/{order.id}/attempts",
        headers=auth_headers(db_session, user),
        json={
            "payment_method_id": str(method.id),
            "transaction_reference": "PROMO-TXN-123",
            "claimed_amount": "50.00",
            "payer_name": "Test User",
            "payer_phone": "+251911000000",
        },
    )

    assert response.status_code == 201
    data = response.json()

    assert data["payment_order_id"] == str(order.id)
    assert Decimal(data["claimed_amount"]) == Decimal("50.00")
    assert data["currency"] == "ETB"
    assert data["status"] == "pending"

    db_session.refresh(order)
    assert order.purchase_type == "listing_promotion"
    assert order.status == "payment_submitted"
