from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.modules.catalogue.models import PropertyCategory, PropertyType
from app.modules.listings.models import Listing
from app.modules.locations.models import Area, Neighborhood, Town
from app.modules.payments import service
from app.modules.payments.models import (
    ContactAccess,
    ContactAccessFeePlan,
    PaymentConfig,
)
from app.modules.users.models import User


def create_user(db_session, name, phone):
    user = User(
        full_name=name,
        phone_number=phone,
        password_hash="test-hash",
    )
    db_session.add(user)
    db_session.flush()
    return user


def create_contact_dependencies(db_session):
    owner = create_user(db_session, "Listing Owner", "+251900000101")
    customer = create_user(db_session, "Customer", "+251900000102")
    admin = create_user(db_session, "Admin", "+251900000103")

    category = PropertyCategory(slug="contact-residential")
    db_session.add(category)
    db_session.flush()
    property_type = PropertyType(
        category_id=category.id,
        slug="contact-room",
    )
    town = Town(slug="contact-town")
    db_session.add_all([property_type, town])
    db_session.flush()
    neighborhood = Neighborhood(town_id=town.id, slug="contact-center")
    db_session.add(neighborhood)
    db_session.flush()
    area = Area(neighborhood_id=neighborhood.id, slug="contact-area")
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
    payment_config = PaymentConfig(
        id=1,
        payment_window_hours=24,
        max_payment_attempts=3,
    )
    db_session.add_all([listing, payment_config])
    db_session.commit()
    return owner, customer, admin, listing


def create_fee_plan(db_session, admin, **overrides):
    values = {
        "amount": Decimal("79.00"),
        "currency": "ETB",
        "access_duration_days": 5,
    }
    values.update(overrides)
    return service.create_contact_access_fee_plan(
        db_session,
        admin_id=admin.id,
        **values,
    )


def test_contact_access_fee_plans_are_versioned_and_keep_history(db_session):
    _, _, admin, _ = create_contact_dependencies(db_session)

    first = create_fee_plan(db_session, admin)
    second = create_fee_plan(
        db_session,
        admin,
        amount=Decimal("99.00"),
        currency="USD",
        access_duration_days=14,
    )

    assert first.version == 1
    assert first.amount == Decimal("79.00")
    assert first.access_duration_days == 5
    assert first.is_active is False
    assert second.version == 2
    assert second.amount == Decimal("99.00")
    assert second.currency == "USD"
    assert second.access_duration_days == 14
    assert second.is_active is True
    assert service.list_contact_access_fee_plans(db_session) == [second, first]


def test_activating_historical_contact_access_plan_deactivates_current(
    db_session,
):
    _, _, admin, _ = create_contact_dependencies(db_session)
    first = create_fee_plan(db_session, admin)
    second = create_fee_plan(db_session, admin)

    activated = service.update_contact_access_fee_plan_status(
        db_session,
        plan_id=first.id,
        is_active=True,
    )

    assert activated.is_active is True
    assert db_session.get(ContactAccessFeePlan, second.id).is_active is False


def test_contact_access_fee_plan_deactivation_can_leave_no_active_plan(
    db_session,
):
    _, _, admin, _ = create_contact_dependencies(db_session)
    plan = create_fee_plan(db_session, admin)

    service.update_contact_access_fee_plan_status(
        db_session,
        plan_id=plan.id,
        is_active=False,
    )

    assert service.list_contact_access_fee_plans(db_session)[0].is_active is False


@pytest.mark.parametrize(
    ("amount", "currency", "access_duration_days"),
    [
        (Decimal("0.00"), "ETB", 5),
        (Decimal("-1.00"), "ETB", 5),
        (Decimal("10.00"), "usd", 5),
        (Decimal("10.00"), "ETB", 0),
    ],
)
def test_invalid_contact_access_plan_terms_do_not_replace_active_plan(
    db_session,
    amount,
    currency,
    access_duration_days,
):
    _, _, admin, _ = create_contact_dependencies(db_session)
    current_plan = create_fee_plan(db_session, admin)

    with pytest.raises(service.ContactAccessFeePlanConflictError):
        create_fee_plan(
            db_session,
            admin,
            amount=amount,
            currency=currency,
            access_duration_days=access_duration_days,
        )

    db_session.expire_all()
    assert db_session.get(ContactAccessFeePlan, current_plan.id).is_active is True
    assert len(service.list_contact_access_fee_plans(db_session)) == 1


def test_missing_contact_access_plan_status_update_is_reported(db_session):
    from uuid import uuid4

    with pytest.raises(service.ContactAccessFeePlanNotFoundError):
        service.update_contact_access_fee_plan_status(
            db_session,
            plan_id=uuid4(),
            is_active=True,
        )


def test_contact_access_payment_order_snapshots_active_plan_terms(db_session):
    _, customer, admin, listing = create_contact_dependencies(db_session)
    first_plan = create_fee_plan(db_session, admin, access_duration_days=12)
    order = service.create_contact_access_payment_order(
        db_session,
        listing_id=listing.id,
        user_id=customer.id,
    )

    create_fee_plan(
        db_session,
        admin,
        amount=Decimal("129.00"),
        currency="USD",
        access_duration_days=14,
    )

    assert order.purchase_type == "listing_contact_access"
    assert order.listing_id == listing.id
    assert order.fee_plan_id is None
    assert order.contact_access_fee_plan_id == first_plan.id
    assert order.plan_version == first_plan.version == 1
    assert order.amount == Decimal("79.00")
    assert order.currency == "ETB"
    assert order.validity_days is None
    assert order.access_duration_days == 12


def test_existing_order_keeps_duration_after_plan_version_changes(db_session):
    _, customer, admin, listing = create_contact_dependencies(db_session)
    first_plan = create_fee_plan(db_session, admin, access_duration_days=12)
    order = service.create_contact_access_payment_order(
        db_session,
        listing_id=listing.id,
        user_id=customer.id,
    )

    second_plan = create_fee_plan(
        db_session,
        admin,
        access_duration_days=30,
    )

    db_session.refresh(order)
    assert first_plan.access_duration_days == 12
    assert second_plan.access_duration_days == 30
    assert order.access_duration_days == 12


def test_active_contact_entitlement_prevents_another_order(db_session):
    _, customer, admin, listing = create_contact_dependencies(db_session)
    create_fee_plan(db_session, admin)
    order = service.create_contact_access_payment_order(
        db_session,
        listing_id=listing.id,
        user_id=customer.id,
    )
    expires_at = datetime.now(UTC) + timedelta(days=2)
    db_session.add(
        ContactAccess(
            user_id=customer.id,
            listing_id=listing.id,
            payment_order_id=order.id,
            granted_at=datetime.now(UTC),
            expires_at=expires_at,
        )
    )
    db_session.commit()

    with pytest.raises(service.ContactAccessAlreadyAvailableError) as error:
        service.create_contact_access_payment_order(
            db_session,
            listing_id=listing.id,
            user_id=customer.id,
        )

    assert error.value.expires_at == expires_at


def test_expired_contact_entitlement_allows_repurchase(db_session):
    _, customer, admin, listing = create_contact_dependencies(db_session)
    create_fee_plan(db_session, admin)
    old_order = service.create_contact_access_payment_order(
        db_session,
        listing_id=listing.id,
        user_id=customer.id,
    )
    old_order.status = "paid"
    granted_at = datetime.now(UTC) - timedelta(days=6)
    db_session.add(
        ContactAccess(
            user_id=customer.id,
            listing_id=listing.id,
            payment_order_id=old_order.id,
            granted_at=granted_at,
            expires_at=granted_at + timedelta(days=5),
        )
    )
    db_session.commit()

    new_order = service.create_contact_access_payment_order(
        db_session,
        listing_id=listing.id,
        user_id=customer.id,
    )

    assert new_order.id != old_order.id
    assert new_order.status == "awaiting_payment"


def test_contact_access_order_requires_an_active_plan(db_session):
    _, customer, _, listing = create_contact_dependencies(db_session)

    with pytest.raises(service.ActiveContactAccessFeePlanNotFoundError):
        service.create_contact_access_payment_order(
            db_session,
            listing_id=listing.id,
            user_id=customer.id,
        )


def test_customer_cannot_purchase_own_contact_access(db_session):
    owner, _, admin, listing = create_contact_dependencies(db_session)
    create_fee_plan(db_session, admin)

    with pytest.raises(service.ContactAccessSelfPurchaseError):
        service.create_contact_access_payment_order(
            db_session,
            listing_id=listing.id,
            user_id=owner.id,
        )


@pytest.mark.parametrize(
    "field_values",
    [
        {"lifecycle_status": "expired"},
        {"availability_status": "rented"},
        {"hold_expires_at": datetime.now(UTC) + timedelta(hours=1)},
        {"expires_at": datetime.now(UTC) - timedelta(seconds=1)},
    ],
)
def test_contact_access_order_rejects_ineligible_listing(
    db_session,
    field_values,
):
    _, customer, admin, listing = create_contact_dependencies(db_session)
    create_fee_plan(db_session, admin)
    for field, value in field_values.items():
        setattr(listing, field, value)
    db_session.commit()

    with pytest.raises(service.ContactAccessListingNotEligibleError):
        service.create_contact_access_payment_order(
            db_session,
            listing_id=listing.id,
            user_id=customer.id,
        )
