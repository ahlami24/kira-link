from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.modules.listings.models import Listing
from app.modules.payments.models import (
    ContactAccess,
    ContactAccessFeePlan,
    PaymentAttempt,
    PaymentConfig,
    PaymentDecisionAudit,
    PaymentMethod,
    PaymentOrder,
)
from app.modules.payments.service import (
    ContactAccessListingNotEligibleError,
    PaymentAttemptNotFoundError,
    PaymentAttemptNotPendingError,
    PaymentConfigNotFoundError,
    confirm_payment_attempt,
    reject_payment_attempt,
)
from app.modules.users.models import User
from tests.test_payment_attempt_models import (
    create_attempt_dependencies,
    create_payment_attempt,
)


def create_admin(db_session):
    admin = User(
        full_name="Payment Admin",
        phone_number="+251900000099",
        password_hash="test-hash",
        is_admin=True,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def create_payment_config(db_session, **overrides):
    values = {
        "id": 1,
        "payment_window_hours": 24,
        "max_payment_attempts": 3,
    }
    values.update(overrides)

    config = PaymentConfig(**values)
    db_session.add(config)
    db_session.flush()
    return config


def create_verification_dependencies(db_session):
    owner, order, method = create_attempt_dependencies(db_session)

    order.status = "payment_submitted"

    listing = db_session.get(Listing, order.listing_id)
    listing.lifecycle_status = "approved_unpaid"

    attempt = create_payment_attempt(
        db_session,
        order,
        method,
    )

    admin = create_admin(db_session)
    create_payment_config(db_session)

    db_session.commit()

    return owner, order, listing, attempt, admin


def create_contact_verification_dependencies(db_session):
    owner, order, method = create_attempt_dependencies(db_session)
    listing = db_session.get(Listing, order.listing_id)
    listing.lifecycle_status = "published"
    listing.availability_status = "available"

    admin = create_admin(db_session)
    fee_plan = ContactAccessFeePlan(
        version=1,
        amount=Decimal("79.00"),
        currency="ETB",
        is_active=True,
        created_by=admin.id,
    )
    db_session.add(fee_plan)
    db_session.flush()

    order.purchase_type = "listing_contact_access"
    order.fee_plan_id = None
    order.contact_access_fee_plan_id = fee_plan.id
    order.plan_version = fee_plan.version
    order.amount = fee_plan.amount
    order.currency = fee_plan.currency
    order.validity_days = None
    order.access_duration_days = 5
    order.status = "payment_submitted"

    attempt = create_payment_attempt(
        db_session,
        order,
        method,
        claimed_amount=fee_plan.amount,
    )
    create_payment_config(db_session)
    db_session.commit()
    return owner, order, listing, attempt, admin


def get_attempt_method(db_session, attempt):
    return db_session.get(PaymentMethod, attempt.payment_method_id)


def test_confirm_payment_attempt_successfully(db_session):
    _, order, listing, attempt, admin = create_verification_dependencies(db_session)

    confirmed = confirm_payment_attempt(
        db_session,
        attempt_id=attempt.id,
        verified_amount=Decimal("100.00"),
        admin_id=admin.id,
    )

    db_session.refresh(order)
    db_session.refresh(listing)

    audit = db_session.query(PaymentDecisionAudit).one()

    assert confirmed.status == "confirmed"
    assert confirmed.verified_amount == Decimal("100.00")
    assert confirmed.verified_by == admin.id
    assert confirmed.verified_at is not None

    assert order.status == "paid"

    assert listing.lifecycle_status == "published"
    assert listing.expires_at is not None

    assert audit.decision == "confirmed"
    assert audit.attempt_status_before == "pending"
    assert audit.attempt_status_after == "confirmed"
    assert audit.order_status_before == "payment_submitted"
    assert audit.order_status_after == "paid"
    assert audit.verified_amount == Decimal("100.00")
    assert audit.admin_id == admin.id
    assert audit.amount_mismatch_override is False


def test_confirmation_uses_payment_order_validity_days(db_session):
    _, order, listing, attempt, admin = create_verification_dependencies(db_session)

    order.validity_days = 45
    db_session.commit()

    before_confirmation = datetime.now(UTC)

    confirm_payment_attempt(
        db_session,
        attempt_id=attempt.id,
        verified_amount=Decimal("100.00"),
        admin_id=admin.id,
    )

    db_session.refresh(listing)

    expires_at = listing.expires_at

    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)

    expected_minimum = before_confirmation + timedelta(days=45)

    assert expires_at >= expected_minimum


def test_contact_access_confirmation_grants_five_day_access_without_publishing(
    db_session,
):
    _, order, listing, attempt, admin = create_contact_verification_dependencies(
        db_session
    )
    original_expiry = listing.expires_at
    before_confirmation = datetime.now(UTC)

    confirmed = confirm_payment_attempt(
        db_session,
        attempt_id=attempt.id,
        verified_amount=order.amount,
        admin_id=admin.id,
    )

    after_confirmation = datetime.now(UTC)
    db_session.refresh(order)
    db_session.refresh(listing)
    entitlement = db_session.query(ContactAccess).one()
    audit = db_session.query(PaymentDecisionAudit).one()

    granted_at = entitlement.granted_at
    expires_at = entitlement.expires_at
    if granted_at.tzinfo is None:
        granted_at = granted_at.replace(tzinfo=UTC)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)

    assert confirmed.status == "confirmed"
    assert order.status == "paid"
    assert entitlement.user_id == order.user_id
    assert entitlement.listing_id == listing.id
    assert entitlement.payment_order_id == order.id
    assert before_confirmation <= granted_at <= after_confirmation
    assert expires_at - granted_at == timedelta(days=5)
    assert listing.lifecycle_status == "published"
    assert listing.expires_at == original_expiry
    assert audit.decision == "confirmed"
    assert audit.verified_amount == order.amount
    assert audit.order_status_after == "paid"


def test_contact_access_confirmation_uses_order_duration(db_session):
    _, order, _, attempt, admin = create_contact_verification_dependencies(db_session)
    order.access_duration_days = 11
    db_session.commit()

    confirm_payment_attempt(
        db_session,
        attempt_id=attempt.id,
        verified_amount=order.amount,
        admin_id=admin.id,
    )

    entitlement = db_session.query(ContactAccess).one()
    assert entitlement.expires_at - entitlement.granted_at == timedelta(days=11)


def test_failed_contact_access_confirmation_creates_no_entitlement(db_session):
    _, order, _, attempt, admin = create_contact_verification_dependencies(db_session)

    with pytest.raises(ValueError):
        confirm_payment_attempt(
            db_session,
            attempt_id=attempt.id,
            verified_amount=Decimal("70.00"),
            admin_id=admin.id,
        )

    db_session.refresh(attempt)
    db_session.refresh(order)
    assert attempt.status == "pending"
    assert order.status == "payment_submitted"
    assert db_session.query(ContactAccess).count() == 0
    assert db_session.query(PaymentDecisionAudit).count() == 0


def test_contact_access_confirmation_rolls_back_partial_fulfillment(
    db_session,
    monkeypatch,
):
    _, order, listing, attempt, admin = create_contact_verification_dependencies(
        db_session
    )

    def fail_after_flush():
        db_session.flush()
        raise RuntimeError("Simulated commit failure.")

    monkeypatch.setattr(db_session, "commit", fail_after_flush)

    with pytest.raises(RuntimeError, match="Simulated commit failure"):
        confirm_payment_attempt(
            db_session,
            attempt_id=attempt.id,
            verified_amount=order.amount,
            admin_id=admin.id,
        )

    db_session.expire_all()
    assert db_session.get(PaymentAttempt, attempt.id).status == "pending"
    assert db_session.get(PaymentOrder, order.id).status == "payment_submitted"
    assert db_session.get(Listing, listing.id).lifecycle_status == "published"
    assert db_session.query(ContactAccess).count() == 0
    assert db_session.query(PaymentDecisionAudit).count() == 0


def test_contact_access_confirmation_rejects_listing_that_is_no_longer_eligible(
    db_session,
):
    _, order, listing, attempt, admin = create_contact_verification_dependencies(
        db_session
    )
    listing.availability_status = "rented"
    db_session.commit()

    with pytest.raises(ContactAccessListingNotEligibleError):
        confirm_payment_attempt(
            db_session,
            attempt_id=attempt.id,
            verified_amount=order.amount,
            admin_id=admin.id,
        )

    db_session.refresh(attempt)
    db_session.refresh(order)
    assert attempt.status == "pending"
    assert order.status == "payment_submitted"
    assert db_session.query(ContactAccess).count() == 0
    assert db_session.query(PaymentDecisionAudit).count() == 0


def test_confirmation_rejects_amount_mismatch_without_override(
    db_session,
):
    _, order, listing, attempt, admin = create_verification_dependencies(db_session)

    with pytest.raises(ValueError):
        confirm_payment_attempt(
            db_session,
            attempt_id=attempt.id,
            verified_amount=Decimal("90.00"),
            admin_id=admin.id,
        )

    db_session.refresh(attempt)
    db_session.refresh(order)
    db_session.refresh(listing)

    assert attempt.status == "pending"
    assert order.status == "payment_submitted"
    assert listing.lifecycle_status == "approved_unpaid"
    assert db_session.query(PaymentDecisionAudit).count() == 0


def test_confirmation_accepts_amount_mismatch_with_override(
    db_session,
):
    _, order, listing, attempt, admin = create_verification_dependencies(db_session)

    confirmed = confirm_payment_attempt(
        db_session,
        attempt_id=attempt.id,
        verified_amount=Decimal("90.00"),
        admin_id=admin.id,
        amount_mismatch_override=True,
        reason="Verified partial payment and authorized override.",
    )

    audit = db_session.query(PaymentDecisionAudit).one()

    assert confirmed.status == "confirmed"
    assert confirmed.verified_amount == Decimal("90.00")
    assert order.status == "paid"
    assert listing.lifecycle_status == "published"

    assert audit.amount_mismatch_override is True
    assert audit.reason == "Verified partial payment and authorized override."


def test_confirmation_requires_reason_for_amount_override(db_session):
    _, _, _, attempt, admin = create_verification_dependencies(db_session)

    with pytest.raises(ValueError):
        confirm_payment_attempt(
            db_session,
            attempt_id=attempt.id,
            verified_amount=Decimal("90.00"),
            admin_id=admin.id,
            amount_mismatch_override=True,
        )


def test_confirmation_rejects_non_positive_verified_amount(db_session):
    _, _, _, attempt, admin = create_verification_dependencies(db_session)

    with pytest.raises(ValueError):
        confirm_payment_attempt(
            db_session,
            attempt_id=attempt.id,
            verified_amount=Decimal("0.00"),
            admin_id=admin.id,
        )


def test_confirmation_rejects_missing_attempt(db_session):
    from uuid import uuid4

    admin = create_admin(db_session)

    with pytest.raises(PaymentAttemptNotFoundError):
        confirm_payment_attempt(
            db_session,
            attempt_id=uuid4(),
            verified_amount=Decimal("100.00"),
            admin_id=admin.id,
        )


def test_confirmation_rejects_already_decided_attempt(db_session):
    _, _, _, attempt, admin = create_verification_dependencies(db_session)

    attempt.status = "rejected"
    db_session.commit()

    with pytest.raises(PaymentAttemptNotPendingError):
        confirm_payment_attempt(
            db_session,
            attempt_id=attempt.id,
            verified_amount=Decimal("100.00"),
            admin_id=admin.id,
        )


def test_reject_payment_attempt_successfully(db_session):
    _, order, _, attempt, admin = create_verification_dependencies(db_session)

    rejected = reject_payment_attempt(
        db_session,
        attempt_id=attempt.id,
        admin_id=admin.id,
        reason="Transaction reference could not be verified.",
    )

    db_session.refresh(order)

    audit = db_session.query(PaymentDecisionAudit).one()

    assert rejected.status == "rejected"
    assert rejected.rejection_reason == ("Transaction reference could not be verified.")

    assert order.status == "awaiting_payment"

    assert audit.decision == "rejected"
    assert audit.attempt_status_before == "pending"
    assert audit.attempt_status_after == "rejected"
    assert audit.order_status_before == "payment_submitted"
    assert audit.order_status_after == "awaiting_payment"
    assert audit.verified_amount is None
    assert audit.reason == "Transaction reference could not be verified."
    assert audit.admin_id == admin.id


@pytest.mark.parametrize("reason", [None, "", "   "])
def test_rejection_requires_reason(db_session, reason):
    _, _, _, attempt, admin = create_verification_dependencies(db_session)

    with pytest.raises(ValueError):
        reject_payment_attempt(
            db_session,
            attempt_id=attempt.id,
            admin_id=admin.id,
            reason=reason,
        )


def test_rejection_expires_order_when_payment_window_has_expired(
    db_session,
):
    _, order, _, attempt, admin = create_verification_dependencies(db_session)

    order.expires_at = datetime.now(UTC) - timedelta(hours=1)
    db_session.commit()

    reject_payment_attempt(
        db_session,
        attempt_id=attempt.id,
        admin_id=admin.id,
        reason="Payment was not received within the payment window.",
    )

    db_session.refresh(order)

    assert order.status == "expired"

    audit = db_session.query(PaymentDecisionAudit).one()
    assert audit.order_status_after == "expired"


def test_rejection_expires_order_when_attempt_limit_is_reached(
    db_session,
):
    _, order, _, attempt, admin = create_verification_dependencies(db_session)

    method = get_attempt_method(db_session, attempt)

    create_payment_attempt(
        db_session,
        order,
        method,
        transaction_reference="SECOND-REF",
        normalized_reference="second-ref",
        status="rejected",
    )

    create_payment_attempt(
        db_session,
        order,
        method,
        transaction_reference="THIRD-REF",
        normalized_reference="third-ref",
        status="rejected",
    )

    db_session.commit()

    reject_payment_attempt(
        db_session,
        attempt_id=attempt.id,
        admin_id=admin.id,
        reason="Final payment attempt rejected.",
    )

    db_session.refresh(order)

    assert order.status == "expired"

    audit = db_session.query(PaymentDecisionAudit).one()
    assert audit.order_status_after == "expired"


def test_rejection_allows_transaction_reference_reuse(db_session):
    _, order, _, attempt, admin = create_verification_dependencies(db_session)

    reject_payment_attempt(
        db_session,
        attempt_id=attempt.id,
        admin_id=admin.id,
        reason="Incorrect transaction reference.",
    )

    method = get_attempt_method(db_session, attempt)

    retry = create_payment_attempt(
        db_session,
        order,
        method,
        transaction_reference=" ab 123-x ",
        normalized_reference="AB123-X",
    )

    db_session.commit()

    assert retry.id is not None
    assert retry.status == "pending"


def test_rejection_rejects_already_decided_attempt(db_session):
    _, _, _, attempt, admin = create_verification_dependencies(db_session)

    attempt.status = "confirmed"
    db_session.commit()

    with pytest.raises(PaymentAttemptNotPendingError):
        reject_payment_attempt(
            db_session,
            attempt_id=attempt.id,
            admin_id=admin.id,
            reason="Late rejection.",
        )


def test_rejection_requires_payment_configuration(db_session):
    _, _, _, attempt, admin = create_verification_dependencies(db_session)

    db_session.query(PaymentConfig).delete()
    db_session.commit()

    with pytest.raises(PaymentConfigNotFoundError):
        reject_payment_attempt(
            db_session,
            attempt_id=attempt.id,
            admin_id=admin.id,
            reason="Transaction could not be verified.",
        )
