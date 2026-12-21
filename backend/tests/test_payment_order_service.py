import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.modules.catalogue.models import PropertyCategory, PropertyType
from app.modules.listings.models import Listing
from app.modules.locations.models import Area, Neighborhood, Town
from app.modules.payments.models import (
    ListingFeePlan,
    PaymentConfig,
    PaymentOrder,
)
from app.modules.payments.service import (
    ActiveListingFeePlanNotFoundError,
    InactivePropertyTypeError,
    ListingNotEligibleError,
    ListingNotFoundError,
    ListingOwnershipError,
    PaymentConfigNotFoundError,
    ZeroFeePlanError,
    create_payment_order,
    update_listing_fee_plan_status,
)
from app.modules.payments.service import (
    create_listing_fee_plan as create_listing_fee_plan_service,
)
from app.modules.users.models import User


def create_user(db_session, phone_number="+251900000001"):
    user = User(
        full_name="Test Owner",
        phone_number=phone_number,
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
        monthly_rent=Decimal("5000.00"),
        description="Test listing",
    )
    db_session.add(listing)
    db_session.flush()

    return listing


@pytest.fixture
def payment_dependencies(db_session):
    user = create_user(db_session)
    plan = create_listing_fee_plan(db_session, user)

    property_type = db_session.get(PropertyType, plan.property_type_id)
    listing = create_listing(db_session, user, property_type)
    listing.lifecycle_status = "approved_unpaid"

    payment_config = PaymentConfig(
        id=1,
        payment_window_hours=24,
        max_payment_attempts=3,
    )
    db_session.add(payment_config)

    db_session.commit()

    return user, plan, listing


def test_create_payment_order_successfully(
    db_session,
    payment_dependencies,
):
    user, plan, listing = payment_dependencies
    payment_config = db_session.get(PaymentConfig, 1)
    payment_config.payment_window_hours = 12
    db_session.commit()

    before = datetime.now(UTC)

    order = create_payment_order(
        db_session,
        listing_id=listing.id,
        user_id=user.id,
    )

    after = datetime.now(UTC)

    assert isinstance(order, PaymentOrder)
    assert order.listing_id == listing.id
    assert order.user_id == user.id
    assert order.fee_plan_id == plan.id
    assert order.plan_version == plan.version
    assert order.amount == Decimal("100.00")
    assert order.currency == "ETB"
    assert order.validity_days == 30
    assert order.status == "awaiting_payment"

    expires_at = order.expires_at.replace(tzinfo=UTC)

    assert before + timedelta(hours=12) <= expires_at
    assert expires_at <= after + timedelta(hours=12)


def test_create_payment_order_prefers_town_plan_and_snapshots_its_terms(
    db_session,
    payment_dependencies,
):
    user, global_plan, listing = payment_dependencies
    area = db_session.get(Area, listing.area_id)
    town_id = db_session.get(Neighborhood, area.neighborhood_id).town_id
    town_plan = create_listing_fee_plan_service(
        db_session,
        property_type_id=global_plan.property_type_id,
        town_id=town_id,
        amount=Decimal("250.00"),
        currency="ETB",
        validity_days=60,
        admin_id=user.id,
    )

    order = create_payment_order(
        db_session,
        listing_id=listing.id,
        user_id=user.id,
    )

    assert global_plan.is_active is True
    assert order.fee_plan_id == town_plan.id
    assert order.plan_version == town_plan.version
    assert order.amount == Decimal("250.00")
    assert order.currency == "ETB"
    assert order.validity_days == 60


def test_create_payment_order_falls_back_to_global_plan_when_town_plan_inactive(
    db_session,
    payment_dependencies,
):
    user, global_plan, listing = payment_dependencies
    area = db_session.get(Area, listing.area_id)
    town_id = db_session.get(Neighborhood, area.neighborhood_id).town_id
    town_plan = create_listing_fee_plan_service(
        db_session,
        property_type_id=global_plan.property_type_id,
        town_id=town_id,
        amount=Decimal("250.00"),
        currency="ETB",
        validity_days=60,
        admin_id=user.id,
    )
    update_listing_fee_plan_status(
        db_session,
        plan_id=town_plan.id,
        is_active=False,
    )

    order = create_payment_order(
        db_session,
        listing_id=listing.id,
        user_id=user.id,
    )

    assert order.fee_plan_id == global_plan.id
    assert order.plan_version == global_plan.version
    assert order.amount == global_plan.amount
    assert order.currency == global_plan.currency
    assert order.validity_days == global_plan.validity_days


def test_create_payment_order_does_not_fall_back_for_zero_fee_town_plan(
    db_session,
    payment_dependencies,
):
    user, global_plan, listing = payment_dependencies
    area = db_session.get(Area, listing.area_id)
    town_id = db_session.get(Neighborhood, area.neighborhood_id).town_id
    create_listing_fee_plan_service(
        db_session,
        property_type_id=global_plan.property_type_id,
        town_id=town_id,
        amount=Decimal("0.00"),
        currency="ETB",
        validity_days=30,
        admin_id=user.id,
    )

    with pytest.raises(ZeroFeePlanError):
        create_payment_order(
            db_session,
            listing_id=listing.id,
            user_id=user.id,
        )


def test_create_payment_order_rejects_nonexistent_listing(
    db_session,
    payment_dependencies,
):
    user, _, _ = payment_dependencies

    with pytest.raises(ListingNotFoundError):
        create_payment_order(
            db_session,
            listing_id=uuid.uuid4(),
            user_id=user.id,
        )


def test_create_payment_order_rejects_different_owner(
    db_session,
    payment_dependencies,
):
    _, _, listing = payment_dependencies

    another_user = create_user(
        db_session,
        phone_number="+251900000002",
    )
    db_session.commit()

    with pytest.raises(ListingOwnershipError):
        create_payment_order(
            db_session,
            listing_id=listing.id,
            user_id=another_user.id,
        )


@pytest.mark.parametrize(
    "status",
    ["draft", "pending_review", "rejected", "published"],
)
def test_create_payment_order_rejects_ineligible_listing(
    db_session,
    payment_dependencies,
    status,
):
    user, _, listing = payment_dependencies
    listing.lifecycle_status = status
    db_session.commit()

    with pytest.raises(ListingNotEligibleError):
        create_payment_order(
            db_session,
            listing_id=listing.id,
            user_id=user.id,
        )


def test_create_payment_order_rejects_inactive_property_type(
    db_session,
    payment_dependencies,
):
    user, plan, listing = payment_dependencies

    property_type = db_session.get(PropertyType, plan.property_type_id)
    property_type.is_active = False
    db_session.commit()

    with pytest.raises(InactivePropertyTypeError):
        create_payment_order(
            db_session,
            listing_id=listing.id,
            user_id=user.id,
        )


def test_create_payment_order_returns_existing_unexpired_order(
    db_session,
    payment_dependencies,
):
    user, _, listing = payment_dependencies

    first_order = create_payment_order(
        db_session,
        listing_id=listing.id,
        user_id=user.id,
    )

    second_order = create_payment_order(
        db_session,
        listing_id=listing.id,
        user_id=user.id,
    )

    assert second_order.id == first_order.id


def test_create_payment_order_expires_old_order_and_creates_replacement(
    db_session,
    payment_dependencies,
):
    user, _, listing = payment_dependencies

    first_order = create_payment_order(
        db_session,
        listing_id=listing.id,
        user_id=user.id,
    )

    first_order.expires_at = datetime.now(UTC) - timedelta(hours=1)
    db_session.commit()

    # Force SQLite to reload its stored (naive) datetime.
    db_session.expire(first_order, ["expires_at"])

    second_order = create_payment_order(
        db_session,
        listing_id=listing.id,
        user_id=user.id,
    )

    assert first_order.status == "expired"
    assert second_order.id != first_order.id
    assert second_order.status == "awaiting_payment"


def test_create_payment_order_preserves_submitted_order(
    db_session,
    payment_dependencies,
):
    user, _, listing = payment_dependencies

    first_order = create_payment_order(
        db_session,
        listing_id=listing.id,
        user_id=user.id,
    )

    first_order.status = "payment_submitted"
    first_order.expires_at = datetime.now(UTC) + timedelta(hours=1)
    db_session.commit()

    second_order = create_payment_order(
        db_session,
        listing_id=listing.id,
        user_id=user.id,
    )

    assert second_order.id == first_order.id
    assert second_order.status == "payment_submitted"


def test_create_payment_order_rejects_missing_active_fee_plan(
    db_session,
    payment_dependencies,
):
    user, plan, listing = payment_dependencies

    plan.is_active = False
    db_session.commit()

    with pytest.raises(ActiveListingFeePlanNotFoundError):
        create_payment_order(
            db_session,
            listing_id=listing.id,
            user_id=user.id,
        )


def test_create_payment_order_rejects_zero_fee_plan(
    db_session,
    payment_dependencies,
):
    user, plan, listing = payment_dependencies

    plan.amount = Decimal("0.00")
    db_session.commit()

    with pytest.raises(ZeroFeePlanError):
        create_payment_order(
            db_session,
            listing_id=listing.id,
            user_id=user.id,
        )


def test_create_payment_order_rejects_missing_payment_config(
    db_session,
    payment_dependencies,
):
    user, _, listing = payment_dependencies

    payment_config = db_session.get(PaymentConfig, 1)
    db_session.delete(payment_config)
    db_session.commit()

    with pytest.raises(PaymentConfigNotFoundError):
        create_payment_order(
            db_session,
            listing_id=listing.id,
            user_id=user.id,
        )
