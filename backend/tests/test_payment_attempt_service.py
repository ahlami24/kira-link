import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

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
from app.modules.payments.service import (
    DuplicatePaymentReferenceError,
    PaymentAttemptLimitExceededError,
    PaymentMethodInactiveError,
    PaymentMethodNotFoundError,
    PaymentOrderExpiredError,
    PaymentOrderNotFoundError,
    PaymentOrderNotPayableError,
    PaymentOrderOwnershipError,
    PendingPaymentAttemptExistsError,
    submit_payment_attempt,
)
from app.modules.promotions.models import PromotionPlan, PromotionType
from app.modules.users.models import User


def create_payment_dependencies(db_session):
    user = User(
        full_name="Test Owner",
        phone_number="+251900000001",
        password_hash="test-hash",
    )
    db_session.add(user)
    db_session.flush()

    category = PropertyCategory(slug="residential")
    db_session.add(category)
    db_session.flush()

    property_type = PropertyType(
        category_id=category.id,
        slug="room",
    )
    db_session.add(property_type)
    db_session.flush()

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

    fee_plan = ListingFeePlan(
        property_type_id=property_type.id,
        version=1,
        amount=Decimal("100.00"),
        currency="ETB",
        validity_days=30,
        is_active=True,
        created_by=user.id,
    )
    db_session.add(fee_plan)
    db_session.flush()

    order = PaymentOrder(
        listing_id=listing.id,
        user_id=user.id,
        fee_plan_id=fee_plan.id,
        plan_version=1,
        amount=Decimal("100.00"),
        currency="ETB",
        validity_days=30,
        status="awaiting_payment",
        expires_at=datetime.now(UTC) + timedelta(hours=24),
    )
    db_session.add(order)

    method = PaymentMethod(
        name="Telebirr",
        code="telebirr",
        instructions="Send payment to the displayed account.",
        created_by=user.id,
    )
    db_session.add(method)

    config = PaymentConfig(
        id=1,
        payment_window_hours=24,
        max_payment_attempts=3,
    )
    db_session.add(config)

    db_session.commit()

    return user, order, method


def test_submit_payment_attempt_successfully(db_session):
    user, order, method = create_payment_dependencies(db_session)

    attempt = submit_payment_attempt(
        db_session,
        payment_order_id=order.id,
        user_id=user.id,
        payment_method_id=method.id,
        transaction_reference="TXN-12345",
        claimed_amount=Decimal("100.00"),
        payer_name="Test Owner",
        payer_phone="+251900000001",
    )

    assert isinstance(attempt, PaymentAttempt)
    assert attempt.payment_order_id == order.id
    assert attempt.payment_method_id == method.id
    assert attempt.transaction_reference == "TXN-12345"
    assert attempt.normalized_reference == "txn-12345"
    assert attempt.claimed_amount == Decimal("100.00")
    assert attempt.currency == "ETB"
    assert attempt.payer_name == "Test Owner"
    assert attempt.payer_phone == "+251900000001"
    assert attempt.status == "pending"
    assert attempt.verified_amount is None
    assert attempt.verified_by is None

    db_session.refresh(order)
    assert order.status == "payment_submitted"


def test_submit_payment_attempt_rejects_nonexistent_order(db_session):
    user, _, method = create_payment_dependencies(db_session)

    with pytest.raises(PaymentOrderNotFoundError):
        submit_payment_attempt(
            db_session,
            payment_order_id=uuid.uuid4(),
            user_id=user.id,
            payment_method_id=method.id,
            transaction_reference="TXN-12345",
            claimed_amount=Decimal("100.00"),
            payer_name=None,
            payer_phone="+251900000001",
        )


def test_submit_payment_attempt_rejects_different_owner(db_session):
    user, order, method = create_payment_dependencies(db_session)

    another_user = User(
        full_name="Another Owner",
        phone_number="+251900000002",
        password_hash="test-hash",
    )
    db_session.add(another_user)
    db_session.commit()

    with pytest.raises(PaymentOrderOwnershipError):
        submit_payment_attempt(
            db_session,
            payment_order_id=order.id,
            user_id=another_user.id,
            payment_method_id=method.id,
            transaction_reference="TXN-12345",
            claimed_amount=Decimal("100.00"),
            payer_name=None,
            payer_phone="+251900000002",
        )


def test_submit_payment_attempt_rejects_inactive_method(db_session):
    user, order, method = create_payment_dependencies(db_session)
    method.is_active = False
    db_session.commit()

    with pytest.raises(PaymentMethodInactiveError):
        submit_payment_attempt(
            db_session,
            payment_order_id=order.id,
            user_id=user.id,
            payment_method_id=method.id,
            transaction_reference="TXN-12345",
            claimed_amount=Decimal("100.00"),
            payer_name=None,
            payer_phone="+251900000001",
        )


def test_submit_payment_attempt_rejects_expired_order(db_session):
    user, order, method = create_payment_dependencies(db_session)
    order.expires_at = datetime.now(UTC) - timedelta(hours=1)
    db_session.commit()

    with pytest.raises(PaymentOrderExpiredError):
        submit_payment_attempt(
            db_session,
            payment_order_id=order.id,
            user_id=user.id,
            payment_method_id=method.id,
            transaction_reference="TXN-12345",
            claimed_amount=Decimal("100.00"),
            payer_name=None,
            payer_phone="+251900000001",
        )


def test_submit_payment_attempt_rejects_second_pending_attempt(db_session):
    user, order, method = create_payment_dependencies(db_session)

    submit_payment_attempt(
        db_session,
        payment_order_id=order.id,
        user_id=user.id,
        payment_method_id=method.id,
        transaction_reference="TXN-12345",
        claimed_amount=Decimal("100.00"),
        payer_name=None,
        payer_phone="+251900000001",
    )

    with pytest.raises(PendingPaymentAttemptExistsError):
        submit_payment_attempt(
            db_session,
            payment_order_id=order.id,
            user_id=user.id,
            payment_method_id=method.id,
            transaction_reference="TXN-67890",
            claimed_amount=Decimal("100.00"),
            payer_name=None,
            payer_phone="+251900000001",
        )


def test_submit_payment_attempt_rejects_attempt_limit(db_session):
    user, order, method = create_payment_dependencies(db_session)

    config = db_session.get(PaymentConfig, 1)
    config.max_payment_attempts = 1
    db_session.commit()

    submit_payment_attempt(
        db_session,
        payment_order_id=order.id,
        user_id=user.id,
        payment_method_id=method.id,
        transaction_reference="TXN-12345",
        claimed_amount=Decimal("100.00"),
        payer_name=None,
        payer_phone="+251900000001",
    )

    attempt = db_session.query(PaymentAttempt).first()
    attempt.status = "rejected"
    order.status = "awaiting_payment"
    db_session.commit()

    with pytest.raises(PaymentAttemptLimitExceededError):
        submit_payment_attempt(
            db_session,
            payment_order_id=order.id,
            user_id=user.id,
            payment_method_id=method.id,
            transaction_reference="TXN-67890",
            claimed_amount=Decimal("100.00"),
            payer_name=None,
            payer_phone="+251900000001",
        )


def test_submit_payment_attempt_rejects_nonexistent_method(db_session):

    user, order, _ = create_payment_dependencies(db_session)

    with pytest.raises(PaymentMethodNotFoundError):
        submit_payment_attempt(
            db_session,
            payment_order_id=order.id,
            user_id=user.id,
            payment_method_id=uuid.uuid4(),
            transaction_reference="TXN-12345",
            claimed_amount=Decimal("100.00"),
            payer_name=None,
            payer_phone="+251900000001",
        )


def test_submit_payment_attempt_rejects_paid_order(db_session):
    user, order, method = create_payment_dependencies(db_session)
    order.status = "paid"
    db_session.commit()

    with pytest.raises(PaymentOrderNotPayableError):
        submit_payment_attempt(
            db_session,
            payment_order_id=order.id,
            user_id=user.id,
            payment_method_id=method.id,
            transaction_reference="TXN-12345",
            claimed_amount=Decimal("100.00"),
            payer_name=None,
            payer_phone="+251900000001",
        )


def test_submit_payment_attempt_rejects_duplicate_active_reference(db_session):
    user, order, method = create_payment_dependencies(db_session)

    submit_payment_attempt(
        db_session,
        payment_order_id=order.id,
        user_id=user.id,
        payment_method_id=method.id,
        transaction_reference="TXN-12345",
        claimed_amount=Decimal("100.00"),
        payer_name=None,
        payer_phone="+251900000001",
    )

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

    with pytest.raises(DuplicatePaymentReferenceError):
        submit_payment_attempt(
            db_session,
            payment_order_id=second_order.id,
            user_id=user.id,
            payment_method_id=method.id,
            transaction_reference=" txn-12345 ",
            claimed_amount=Decimal("100.00"),
            payer_name=None,
            payer_phone="+251900000001",
        )


def test_submit_payment_attempt_allows_reference_reuse_after_rejection(
    db_session,
):
    user, order, method = create_payment_dependencies(db_session)

    first_attempt = submit_payment_attempt(
        db_session,
        payment_order_id=order.id,
        user_id=user.id,
        payment_method_id=method.id,
        transaction_reference="TXN-12345",
        claimed_amount=Decimal("100.00"),
        payer_name=None,
        payer_phone="+251900000001",
    )

    first_attempt.status = "rejected"
    order.status = "awaiting_payment"
    db_session.commit()

    second_attempt = submit_payment_attempt(
        db_session,
        payment_order_id=order.id,
        user_id=user.id,
        payment_method_id=method.id,
        transaction_reference="txn-12345",
        claimed_amount=Decimal("100.00"),
        payer_name=None,
        payer_phone="+251900000001",
    )

    assert second_attempt.id != first_attempt.id
    assert second_attempt.status == "pending"
    assert second_attempt.normalized_reference == "txn-12345"


def test_submit_payment_attempt_rejects_blank_payer_phone(db_session):
    user, order, method = create_payment_dependencies(db_session)

    with pytest.raises(ValueError, match="Payer phone"):
        submit_payment_attempt(
            db_session,
            payment_order_id=order.id,
            user_id=user.id,
            payment_method_id=method.id,
            transaction_reference="TXN-12345",
            claimed_amount=Decimal("100.00"),
            payer_name=None,
            payer_phone="   ",
        )


def test_submit_payment_attempt_rejects_non_positive_amount(db_session):
    user, order, method = create_payment_dependencies(db_session)

    with pytest.raises(ValueError, match="Claimed amount"):
        submit_payment_attempt(
            db_session,
            payment_order_id=order.id,
            user_id=user.id,
            payment_method_id=method.id,
            transaction_reference="TXN-12345",
            claimed_amount=Decimal("0.00"),
            payer_name=None,
            payer_phone="+251900000001",
        )


def test_submit_payment_attempt_rejects_phone_longer_than_30_characters(
    db_session,
):
    user, order, method = create_payment_dependencies(db_session)

    with pytest.raises(ValueError, match="30 characters"):
        submit_payment_attempt(
            db_session,
            payment_order_id=order.id,
            user_id=user.id,
            payment_method_id=method.id,
            transaction_reference="TXN-PHONE-LIMIT",
            claimed_amount=Decimal("100.00"),
            payer_name="Test User",
            payer_phone="1" * 31,
        )


def test_submit_payment_attempt_for_promotion_order(db_session):
    user, order, method = create_payment_dependencies(db_session)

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
    db_session.flush()

    order.purchase_type = "listing_promotion"
    order.fee_plan_id = None
    order.validity_days = None
    order.promotion_plan_id = plan.id
    order.promotion_duration_days = plan.duration_days
    order.plan_version = plan.version
    order.amount = plan.amount
    db_session.commit()

    attempt = submit_payment_attempt(
        db_session,
        payment_order_id=order.id,
        user_id=user.id,
        payment_method_id=method.id,
        transaction_reference="PROMO-TXN-123",
        claimed_amount=Decimal("50.00"),
        payer_name="Test Owner",
        payer_phone="+251900000001",
    )

    assert attempt.payment_order_id == order.id
    assert attempt.claimed_amount == Decimal("50.00")
    assert attempt.currency == "ETB"
    assert attempt.status == "pending"

    db_session.refresh(order)
    assert order.purchase_type == "listing_promotion"
    assert order.status == "payment_submitted"
