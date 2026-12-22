from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.modules.catalogue.models import PropertyCategory, PropertyType
from app.modules.listings.models import Listing
from app.modules.locations.models import Area, Neighborhood, Town
from app.modules.payments.models import (
    ContactAccessFeePlan,
    ListingFeePlan,
    PaymentOrder,
)
from app.modules.users.models import User


def create_user(db_session):
    user = User(
        full_name="Test Owner",
        phone_number="+251900000001",
        password_hash="test-hash",
    )
    db_session.add(user)
    db_session.flush()
    return user


def create_listing_fee_plan(db_session, user):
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
    db_session.flush()

    return plan


def create_listing(db_session, user, property_type):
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
    )
    db_session.add(listing)
    db_session.flush()

    return listing


def create_payment_order(db_session, listing, user, plan, **overrides):
    values = {
        "listing_id": listing.id,
        "user_id": user.id,
        "fee_plan_id": plan.id,
        "plan_version": plan.version,
        "amount": plan.amount,
        "currency": plan.currency,
        "validity_days": plan.validity_days,
        "status": "awaiting_payment",
        "expires_at": datetime.now(UTC) + timedelta(hours=24),
    }
    values.update(overrides)

    order = PaymentOrder(**values)
    db_session.add(order)
    return order


def create_order_dependencies(db_session):
    user = create_user(db_session)

    plan = create_listing_fee_plan(db_session, user)

    listing = create_listing(
        db_session,
        user,
        db_session.get(PropertyType, plan.property_type_id),
    )

    return user, plan, listing


def test_payment_order_can_be_created(db_session):
    user, plan, listing = create_order_dependencies(db_session)

    order = create_payment_order(db_session, listing, user, plan)
    db_session.commit()

    assert order.id is not None
    assert order.listing_id == listing.id
    assert order.user_id == user.id
    assert order.fee_plan_id == plan.id
    assert order.plan_version == 1
    assert order.amount == Decimal("100.00")
    assert order.currency == "ETB"
    assert order.validity_days == 30
    assert order.status == "awaiting_payment"
    assert order.expires_at is not None


@pytest.mark.parametrize("amount", ["0.00", "-1.00"])
def test_payment_order_rejects_non_positive_amount(db_session, amount):
    user, plan, listing = create_order_dependencies(db_session)

    create_payment_order(
        db_session,
        listing,
        user,
        plan,
        amount=Decimal(amount),
    )

    with pytest.raises(IntegrityError):
        db_session.commit()


@pytest.mark.parametrize("validity_days", [0, -1])
def test_payment_order_rejects_non_positive_validity(
    db_session,
    validity_days,
):
    user, plan, listing = create_order_dependencies(db_session)

    create_payment_order(
        db_session,
        listing,
        user,
        plan,
        validity_days=validity_days,
    )

    with pytest.raises(IntegrityError):
        db_session.commit()


@pytest.mark.parametrize("plan_version", [0, -1])
def test_payment_order_rejects_non_positive_plan_version(
    db_session,
    plan_version,
):
    user, plan, listing = create_order_dependencies(db_session)

    create_payment_order(
        db_session,
        listing,
        user,
        plan,
        plan_version=plan_version,
    )

    with pytest.raises(IntegrityError):
        db_session.commit()


@pytest.mark.parametrize(
    "status",
    [
        "invalid",
        "pending",
        "completed",
        "",
    ],
)
def test_payment_order_rejects_invalid_status(db_session, status):
    user, plan, listing = create_order_dependencies(db_session)

    create_payment_order(
        db_session,
        listing,
        user,
        plan,
        status=status,
    )

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_payment_order_preserves_snapshot_after_plan_deactivation(db_session):
    user, plan, listing = create_order_dependencies(db_session)

    order = create_payment_order(db_session, listing, user, plan)
    db_session.commit()

    plan.is_active = False
    db_session.commit()

    db_session.refresh(order)

    assert order.amount == Decimal("100.00")
    assert order.currency == "ETB"
    assert order.validity_days == 30
    assert order.plan_version == 1


def test_contact_access_payment_order_can_be_created(db_session):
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
        plan_version=fee_plan.version,
        amount=fee_plan.amount,
        currency=fee_plan.currency,
        validity_days=None,
        access_duration_days=11,
        status="awaiting_payment",
        expires_at=datetime.now(UTC) + timedelta(hours=24),
    )
    db_session.add(order)
    db_session.commit()

    assert order.purchase_type == "listing_contact_access"
    assert order.contact_access_fee_plan_id == fee_plan.id
    assert order.fee_plan_id is None
    assert order.access_duration_days == 11


@pytest.mark.parametrize(
    "overrides",
    [
        {"purchase_type": "unknown"},
        {"contact_access_fee_plan_id": None},
        {"include_listing_fee_plan": True},
        {"access_duration_days": 0},
        {"access_duration_days": -1},
        {"access_duration_days": None},
        {"validity_days": 30},
    ],
)
def test_payment_order_rejects_conflicting_purchase_references(
    db_session,
    overrides,
):
    user, plan, listing = create_order_dependencies(db_session)
    fee_plan = ContactAccessFeePlan(
        version=1,
        amount=Decimal("79.00"),
        currency="ETB",
        is_active=False,
        created_by=user.id,
    )
    db_session.add(fee_plan)
    db_session.flush()

    values = {
        "listing_id": listing.id,
        "purchase_type": "listing_contact_access",
        "user_id": user.id,
        "fee_plan_id": None,
        "contact_access_fee_plan_id": fee_plan.id,
        "plan_version": 1,
        "amount": Decimal("79.00"),
        "currency": "ETB",
        "validity_days": None,
        "access_duration_days": 5,
        "status": "awaiting_payment",
        "expires_at": datetime.now(UTC) + timedelta(hours=24),
    }

    if overrides.pop("include_listing_fee_plan", False):
        values["fee_plan_id"] = plan.id
    values.update(overrides)
    db_session.add(PaymentOrder(**values))

    with pytest.raises(IntegrityError):
        db_session.commit()
