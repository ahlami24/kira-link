from decimal import Decimal
from uuid import uuid4

import pytest

from app.modules.catalogue.models import PropertyCategory, PropertyType
from app.modules.locations.models import Town
from app.modules.payments.service import (
    InactiveTownError,
    TownNotFoundError,
    create_listing_fee_plan,
    list_listing_fee_plans,
    update_listing_fee_plan_status,
)
from app.modules.users.models import User


def create_dependencies(db_session):
    admin = User(
        full_name="Fee Plan Admin",
        phone_number="+251900000001",
        password_hash="test-hash",
        is_admin=True,
    )
    category = PropertyCategory(slug="residential")
    db_session.add_all([admin, category])
    db_session.flush()

    property_type = PropertyType(
        category_id=category.id,
        slug="room",
    )
    first_town = Town(slug="shashamane")
    second_town = Town(slug="adama")
    db_session.add_all([property_type, first_town, second_town])
    db_session.commit()

    return admin, property_type, first_town, second_town


def create_plan(
    db_session,
    admin,
    property_type,
    *,
    town_id=None,
    amount=Decimal("100.00"),
):
    return create_listing_fee_plan(
        db_session,
        property_type_id=property_type.id,
        town_id=town_id,
        amount=amount,
        currency="ETB",
        validity_days=30,
        admin_id=admin.id,
    )


def test_listing_fee_plan_versions_are_independent_per_scope(db_session):
    admin, property_type, first_town, second_town = create_dependencies(db_session)

    global_v1 = create_plan(db_session, admin, property_type)
    first_town_v1 = create_plan(
        db_session,
        admin,
        property_type,
        town_id=first_town.id,
    )
    second_town_v1 = create_plan(
        db_session,
        admin,
        property_type,
        town_id=second_town.id,
    )
    global_v2 = create_plan(db_session, admin, property_type)
    first_town_v2 = create_plan(
        db_session,
        admin,
        property_type,
        town_id=first_town.id,
    )

    assert (global_v1.version, global_v2.version) == (1, 2)
    assert (first_town_v1.version, first_town_v2.version) == (1, 2)
    assert second_town_v1.version == 1
    assert global_v1.town_id is None
    assert first_town_v1.town_id == first_town.id
    assert global_v1.is_active is False
    assert global_v2.is_active is True
    assert first_town_v1.is_active is False
    assert first_town_v2.is_active is True
    assert second_town_v1.is_active is True


def test_town_and_global_plan_activation_is_isolated(db_session):
    admin, property_type, first_town, second_town = create_dependencies(db_session)

    global_v1 = create_plan(db_session, admin, property_type)
    global_v2 = create_plan(db_session, admin, property_type)
    first_town_v1 = create_plan(
        db_session,
        admin,
        property_type,
        town_id=first_town.id,
    )
    first_town_v2 = create_plan(
        db_session,
        admin,
        property_type,
        town_id=first_town.id,
    )
    second_town_v1 = create_plan(
        db_session,
        admin,
        property_type,
        town_id=second_town.id,
    )

    activated_plan = update_listing_fee_plan_status(
        db_session,
        plan_id=first_town_v1.id,
        is_active=True,
    )

    assert activated_plan.is_active is True
    assert first_town_v2.is_active is False
    assert global_v2.is_active is True
    assert second_town_v1.is_active is True

    deactivated_plan = update_listing_fee_plan_status(
        db_session,
        plan_id=first_town_v1.id,
        is_active=False,
    )

    assert deactivated_plan.is_active is False
    assert global_v2.is_active is True
    assert second_town_v1.is_active is True
    assert global_v1.is_active is False


def test_create_town_specific_plan_requires_existing_active_town(db_session):
    admin, property_type, first_town, _ = create_dependencies(db_session)

    with pytest.raises(TownNotFoundError):
        create_plan(
            db_session,
            admin,
            property_type,
            town_id=uuid4(),
        )

    first_town.is_active = False
    db_session.commit()

    with pytest.raises(InactiveTownError):
        create_plan(
            db_session,
            admin,
            property_type,
            town_id=first_town.id,
        )


def test_listing_fee_plan_list_filters_global_town_and_all_scopes(db_session):
    admin, property_type, first_town, second_town = create_dependencies(db_session)

    global_plan = create_plan(db_session, admin, property_type)
    first_town_plan = create_plan(
        db_session,
        admin,
        property_type,
        town_id=first_town.id,
    )
    second_town_plan = create_plan(
        db_session,
        admin,
        property_type,
        town_id=second_town.id,
    )

    all_plans = list_listing_fee_plans(db_session, property_type_id=property_type.id)
    first_town_plans = list_listing_fee_plans(
        db_session,
        property_type_id=property_type.id,
        town_id=first_town.id,
    )
    global_plans = list_listing_fee_plans(
        db_session,
        property_type_id=property_type.id,
        global_only=True,
    )

    assert {plan.id for plan in all_plans} == {
        global_plan.id,
        first_town_plan.id,
        second_town_plan.id,
    }
    assert [plan.id for plan in first_town_plans] == [first_town_plan.id]
    assert [plan.id for plan in global_plans] == [global_plan.id]
