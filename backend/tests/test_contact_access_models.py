from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.modules.payments.models import (
    ContactAccess,
    ContactAccessFeePlan,
    PaymentOrder,
)
from tests.test_payment_order_models import create_order_dependencies


def create_contact_order(db_session):
    user, _, listing = create_order_dependencies(db_session)
    fee_plan = ContactAccessFeePlan(
        version=1,
        amount=Decimal("79.00"),
        currency="ETB",
        is_active=True,
        created_by=user.id,
    )
    db_session.add(fee_plan)
    db_session.flush()
    order = PaymentOrder(
        listing_id=listing.id,
        purchase_type="listing_contact_access",
        user_id=user.id,
        fee_plan_id=None,
        contact_access_fee_plan_id=fee_plan.id,
        plan_version=1,
        amount=fee_plan.amount,
        currency=fee_plan.currency,
        validity_days=None,
        access_duration_days=5,
        status="paid",
        expires_at=datetime.now(UTC) + timedelta(hours=24),
    )
    db_session.add(order)
    db_session.flush()
    return user, listing, order


def test_contact_access_requires_valid_expiration(db_session):
    user, listing, order = create_contact_order(db_session)
    granted_at = datetime.now(UTC)
    db_session.add(
        ContactAccess(
            user_id=user.id,
            listing_id=listing.id,
            payment_order_id=order.id,
            granted_at=granted_at,
            expires_at=granted_at,
        )
    )

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_contact_access_is_unique_per_payment_order(db_session):
    user, listing, order = create_contact_order(db_session)
    granted_at = datetime.now(UTC)
    db_session.add(
        ContactAccess(
            user_id=user.id,
            listing_id=listing.id,
            payment_order_id=order.id,
            granted_at=granted_at,
            expires_at=granted_at + timedelta(days=5),
        )
    )
    db_session.commit()

    db_session.add(
        ContactAccess(
            user_id=user.id,
            listing_id=listing.id,
            payment_order_id=order.id,
            granted_at=granted_at,
            expires_at=granted_at + timedelta(days=5),
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
