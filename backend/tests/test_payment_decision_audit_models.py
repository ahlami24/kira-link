from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.modules.payments.models import PaymentDecisionAudit
from app.modules.users.models import User
from tests.test_payment_attempt_models import (
    create_attempt_dependencies,
    create_payment_attempt,
)


def create_admin(db_session):
    admin = User(
        full_name="Test Admin",
        phone_number="+251900000099",
        password_hash="test-hash",
        is_admin=True,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def create_decision_audit(
    db_session,
    attempt,
    admin,
    **overrides,
):
    values = {
        "payment_attempt_id": attempt.id,
        "payment_order_id": attempt.payment_order_id,
        "admin_id": admin.id,
        "decision": "confirmed",
        "attempt_status_before": "pending",
        "attempt_status_after": "confirmed",
        "order_status_before": "payment_submitted",
        "order_status_after": "paid",
        "verified_amount": Decimal("100.00"),
        "amount_mismatch_override": False,
        "reason": None,
    }
    values.update(overrides)

    audit = PaymentDecisionAudit(**values)
    db_session.add(audit)
    return audit


def create_decision_dependencies(db_session):
    _, order, method = create_attempt_dependencies(db_session)
    order.status = "payment_submitted"

    attempt = create_payment_attempt(
        db_session,
        order,
        method,
    )
    admin = create_admin(db_session)
    db_session.flush()

    return attempt, admin


def test_payment_decision_audit_can_record_confirmation(db_session):
    attempt, admin = create_decision_dependencies(db_session)

    audit = create_decision_audit(
        db_session,
        attempt,
        admin,
    )
    db_session.commit()

    assert audit.id is not None
    assert audit.payment_attempt_id == attempt.id
    assert audit.payment_order_id == attempt.payment_order_id
    assert audit.admin_id == admin.id
    assert audit.decision == "confirmed"
    assert audit.attempt_status_before == "pending"
    assert audit.attempt_status_after == "confirmed"
    assert audit.order_status_before == "payment_submitted"
    assert audit.order_status_after == "paid"
    assert audit.verified_amount == Decimal("100.00")
    assert audit.amount_mismatch_override is False
    assert audit.reason is None
    assert audit.created_at is not None


def test_payment_decision_audit_can_record_rejection(db_session):
    attempt, admin = create_decision_dependencies(db_session)

    audit = create_decision_audit(
        db_session,
        attempt,
        admin,
        decision="rejected",
        attempt_status_after="rejected",
        order_status_after="awaiting_payment",
        verified_amount=None,
        reason="Transaction reference could not be verified.",
    )
    db_session.commit()

    assert audit.id is not None
    assert audit.decision == "rejected"
    assert audit.attempt_status_after == "rejected"
    assert audit.order_status_after == "awaiting_payment"
    assert audit.verified_amount is None
    assert audit.reason == "Transaction reference could not be verified."


@pytest.mark.parametrize("decision", ["invalid", "pending", ""])
def test_payment_decision_audit_rejects_invalid_decision(
    db_session,
    decision,
):
    attempt, admin = create_decision_dependencies(db_session)

    create_decision_audit(
        db_session,
        attempt,
        admin,
        decision=decision,
    )

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_payment_decision_audit_requires_verified_amount_for_confirmation(
    db_session,
):
    attempt, admin = create_decision_dependencies(db_session)

    create_decision_audit(
        db_session,
        attempt,
        admin,
        verified_amount=None,
    )

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_payment_decision_audit_rejects_non_positive_verified_amount(
    db_session,
):
    attempt, admin = create_decision_dependencies(db_session)

    create_decision_audit(
        db_session,
        attempt,
        admin,
        verified_amount=Decimal("0.00"),
    )

    with pytest.raises(IntegrityError):
        db_session.commit()


@pytest.mark.parametrize("reason", [None, "", "   "])
def test_payment_decision_audit_requires_reason_for_rejection(
    db_session,
    reason,
):
    attempt, admin = create_decision_dependencies(db_session)

    create_decision_audit(
        db_session,
        attempt,
        admin,
        decision="rejected",
        attempt_status_after="rejected",
        order_status_after="awaiting_payment",
        verified_amount=None,
        reason=reason,
    )

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_payment_decision_audit_requires_reason_for_amount_override(
    db_session,
):
    attempt, admin = create_decision_dependencies(db_session)

    create_decision_audit(
        db_session,
        attempt,
        admin,
        verified_amount=Decimal("90.00"),
        amount_mismatch_override=True,
        reason=None,
    )

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_payment_decision_audit_accepts_amount_override_with_reason(
    db_session,
):
    attempt, admin = create_decision_dependencies(db_session)

    audit = create_decision_audit(
        db_session,
        attempt,
        admin,
        verified_amount=Decimal("90.00"),
        amount_mismatch_override=True,
        reason="Verified partial payment and authorized override.",
    )
    db_session.commit()

    assert audit.amount_mismatch_override is True
    assert audit.reason == "Verified partial payment and authorized override."


def test_payment_decision_audit_rejects_duplicate_attempt_decision(
    db_session,
):
    attempt, admin = create_decision_dependencies(db_session)

    create_decision_audit(db_session, attempt, admin)
    db_session.commit()

    create_decision_audit(db_session, attempt, admin)

    with pytest.raises(IntegrityError):
        db_session.commit()
