import pytest
from sqlalchemy.exc import IntegrityError

from app.modules.catalogue.models import PropertyCategory, PropertyType
from app.modules.payments.models import ListingFeePlan
from app.modules.users.models import User


def create_property_type(db_session):
    category = PropertyCategory(slug="residential")
    db_session.add(category)
    db_session.flush()

    property_type = PropertyType(
        category_id=category.id,
        slug="room",
    )
    db_session.add(property_type)
    db_session.flush()

    return property_type


def create_admin(db_session):
    admin = User(
        full_name="Admin",
        phone_number="+251900000001",
        password_hash="test-hash",
        is_admin=True,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def create_plan(db_session, property_type, admin, **overrides):
    values = {
        "property_type_id": property_type.id,
        "version": 1,
        "amount": 100,
        "currency": "ETB",
        "validity_days": 30,
        "is_active": True,
        "created_by": admin.id,
    }
    values.update(overrides)

    plan = ListingFeePlan(**values)
    db_session.add(plan)
    return plan


def test_listing_fee_plan_can_be_created(db_session):
    property_type = create_property_type(db_session)
    admin = create_admin(db_session)

    plan = create_plan(db_session, property_type, admin)
    db_session.commit()

    assert plan.id is not None
    assert plan.amount == 100
    assert plan.currency == "ETB"
    assert plan.validity_days == 30


def test_listing_fee_plan_accepts_zero_amount(db_session):
    property_type = create_property_type(db_session)
    admin = create_admin(db_session)

    plan = create_plan(db_session, property_type, admin, amount=0)
    db_session.commit()

    assert plan.amount == 0


def test_listing_fee_plan_rejects_negative_amount(db_session):
    property_type = create_property_type(db_session)
    admin = create_admin(db_session)

    create_plan(db_session, property_type, admin, amount=-1)

    with pytest.raises(IntegrityError):
        db_session.commit()


@pytest.mark.parametrize("validity_days", [0, -1])
def test_listing_fee_plan_rejects_non_positive_validity(
    db_session,
    validity_days,
):
    property_type = create_property_type(db_session)
    admin = create_admin(db_session)

    create_plan(
        db_session,
        property_type,
        admin,
        validity_days=validity_days,
    )

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_listing_fee_plan_rejects_non_positive_version(db_session):
    property_type = create_property_type(db_session)
    admin = create_admin(db_session)

    create_plan(db_session, property_type, admin, version=0)

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_property_type_cannot_have_duplicate_plan_version(db_session):
    property_type = create_property_type(db_session)
    admin = create_admin(db_session)

    create_plan(db_session, property_type, admin)
    db_session.commit()

    create_plan(db_session, property_type, admin)

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_property_type_cannot_have_multiple_active_plans(db_session):
    property_type = create_property_type(db_session)
    admin = create_admin(db_session)

    create_plan(db_session, property_type, admin)
    db_session.commit()

    create_plan(
        db_session,
        property_type,
        admin,
        version=2,
    )

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_property_type_can_have_multiple_inactive_plan_versions(db_session):
    property_type = create_property_type(db_session)
    admin = create_admin(db_session)

    create_plan(
        db_session,
        property_type,
        admin,
        is_active=False,
    )
    create_plan(
        db_session,
        property_type,
        admin,
        version=2,
        is_active=False,
    )

    db_session.commit()
