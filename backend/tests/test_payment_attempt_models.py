from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.modules.payments.models import PaymentAttempt, PaymentMethod
from tests.test_payment_order_models import (
    create_order_dependencies,
    create_payment_order,
)


def create_payment_method(db_session, user):
    method = PaymentMethod(
        name="Telebirr",
        code="telebirr",
        instructions="Send payment to the listed account.",
        created_by=user.id,
    )
    db_session.add(method)
    db_session.flush()
    return method


def create_payment_attempt(db_session, order, method, **overrides):
    values = {
        "payment_order_id": order.id,
        "payment_method_id": method.id,
        "transaction_reference": " ab 123-x ",
        "normalized_reference": "AB123-X",
        "claimed_amount": Decimal("100.00"),
        "currency": "ETB",
        "payer_phone": "+251900000001",
        "status": "pending",
    }
    values.update(overrides)

    attempt = PaymentAttempt(**values)
    db_session.add(attempt)
    return attempt


def create_attempt_dependencies(db_session):
    user, plan, listing = create_order_dependencies(db_session)
    order = create_payment_order(db_session, listing, user, plan)
    method = create_payment_method(db_session, user)
    db_session.flush()
    return user, order, method


def test_payment_attempt_can_be_created(db_session):
    _, order, method = create_attempt_dependencies(db_session)

    attempt = create_payment_attempt(db_session, order, method)
    db_session.commit()

    assert attempt.id is not None
    assert attempt.payment_order_id == order.id
    assert attempt.payment_method_id == method.id
    assert attempt.transaction_reference == " ab 123-x "
    assert attempt.normalized_reference == "AB123-X"
    assert attempt.claimed_amount == Decimal("100.00")
    assert attempt.currency == "ETB"
    assert attempt.payer_phone == "+251900000001"
    assert attempt.payer_name is None
    assert attempt.status == "pending"


def test_payment_attempt_accepts_optional_payer_name(db_session):
    _, order, method = create_attempt_dependencies(db_session)

    attempt = create_payment_attempt(
        db_session,
        order,
        method,
        payer_name="Abebe",
    )
    db_session.commit()

    assert attempt.payer_name == "Abebe"


def test_payment_attempt_requires_payer_phone(db_session):
    _, order, method = create_attempt_dependencies(db_session)

    create_payment_attempt(
        db_session,
        order,
        method,
        payer_phone=None,
    )

    with pytest.raises(IntegrityError):
        db_session.commit()


@pytest.mark.parametrize("amount", ["0.00", "-1.00"])
def test_payment_attempt_rejects_non_positive_amount(db_session, amount):
    _, order, method = create_attempt_dependencies(db_session)

    create_payment_attempt(
        db_session,
        order,
        method,
        claimed_amount=Decimal(amount),
    )

    with pytest.raises(IntegrityError):
        db_session.commit()


@pytest.mark.parametrize("status", ["invalid", "completed", ""])
def test_payment_attempt_rejects_invalid_status(db_session, status):
    _, order, method = create_attempt_dependencies(db_session)

    create_payment_attempt(
        db_session,
        order,
        method,
        status=status,
    )

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_payment_attempt_rejects_duplicate_active_reference(db_session):
    _, order, method = create_attempt_dependencies(db_session)

    create_payment_attempt(db_session, order, method)
    db_session.commit()

    create_payment_attempt(db_session, order, method)

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_rejected_attempt_does_not_reserve_transaction_reference(db_session):
    _, order, method = create_attempt_dependencies(db_session)

    create_payment_attempt(
        db_session,
        order,
        method,
        status="rejected",
    )
    db_session.commit()

    retry = create_payment_attempt(
        db_session,
        order,
        method,
        status="pending",
    )
    db_session.commit()

    assert retry.id is not None
