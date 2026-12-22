from decimal import Decimal
from uuid import uuid4

import pytest

from app.modules.payments import service
from app.modules.promotions.models import PromotionPlan
from app.modules.users.models import User


def create_admin(db_session):
    admin = User(
        full_name="Promotion Admin",
        phone_number="+251900000201",
        password_hash="test-hash",
        is_admin=True,
    )
    db_session.add(admin)
    db_session.commit()
    return admin


def create_promotion_type(db_session, admin, **overrides):
    values = {
        "code": "featured",
        "display_name": "Featured",
        "description": "Featured listing promotion.",
        "display_order": 1,
    }
    values.update(overrides)
    return service.create_promotion_type(
        db_session,
        admin_id=admin.id,
        **values,
    )


def create_plan(db_session, admin, promotion_type, **overrides):
    values = {
        "duration_days": 7,
        "amount": Decimal("50.00"),
    }
    values.update(overrides)
    return service.create_promotion_plan(
        db_session,
        promotion_type_id=promotion_type.id,
        admin_id=admin.id,
        **values,
    )


def test_promotion_types_can_be_created_and_filtered(db_session):
    admin = create_admin(db_session)
    featured = create_promotion_type(db_session, admin)
    urgent = create_promotion_type(
        db_session,
        admin,
        code="urgent",
        display_name="Urgent",
        display_order=2,
    )

    service.update_promotion_type_status(
        db_session,
        promotion_type_id=urgent.id,
        is_active=False,
    )

    assert featured.is_active is True
    assert urgent.is_active is False
    assert service.list_promotion_types(db_session, is_active=True) == [featured]
    assert service.list_promotion_types(db_session, is_active=False) == [urgent]
    assert len(service.list_promotion_types(db_session)) == 2


def test_duplicate_promotion_type_code_is_rejected(db_session):
    admin = create_admin(db_session)
    create_promotion_type(db_session, admin)

    with pytest.raises(service.PromotionTypeConflictError):
        create_promotion_type(db_session, admin)


def test_promotion_plan_versions_and_durations_are_independent(db_session):
    admin = create_admin(db_session)
    promotion_type = create_promotion_type(db_session, admin)

    seven_days_v1 = create_plan(db_session, admin, promotion_type)
    fourteen_days_v2 = create_plan(
        db_session,
        admin,
        promotion_type,
        duration_days=14,
        amount=Decimal("90.00"),
    )
    seven_days_v3 = create_plan(
        db_session,
        admin,
        promotion_type,
        amount=Decimal("60.00"),
    )

    assert (
        seven_days_v1.version,
        fourteen_days_v2.version,
        seven_days_v3.version,
    ) == (1, 2, 3)

    assert seven_days_v1.is_active is False
    assert fourteen_days_v2.is_active is True
    assert seven_days_v3.is_active is True

    assert seven_days_v3.currency == "ETB"
    assert seven_days_v3.amount == Decimal("60.00")
    assert seven_days_v3.created_by == admin.id

    assert service.list_promotion_plans(
        db_session,
        promotion_type_id=promotion_type.id,
        is_active=True,
    ) == [seven_days_v3, fourteen_days_v2]


def test_promotion_plan_versions_are_independent_per_type(db_session):
    admin = create_admin(db_session)
    featured = create_promotion_type(db_session, admin)
    urgent = create_promotion_type(
        db_session,
        admin,
        code="urgent",
        display_name="Urgent",
    )

    featured_plan = create_plan(db_session, admin, featured)
    urgent_plan = create_plan(db_session, admin, urgent)

    assert featured_plan.version == 1
    assert urgent_plan.version == 1


def test_reactivating_historical_plan_replaces_only_same_duration(
    db_session,
):
    admin = create_admin(db_session)
    promotion_type = create_promotion_type(db_session, admin)

    seven_days_v1 = create_plan(db_session, admin, promotion_type)
    seven_days_v2 = create_plan(db_session, admin, promotion_type)
    fourteen_days = create_plan(
        db_session,
        admin,
        promotion_type,
        duration_days=14,
    )

    activated = service.update_promotion_plan_status(
        db_session,
        plan_id=seven_days_v1.id,
        is_active=True,
    )

    assert activated.is_active is True
    assert db_session.get(PromotionPlan, seven_days_v2.id).is_active is False
    assert db_session.get(PromotionPlan, fourteen_days.id).is_active is True


def test_promotion_plan_can_be_deactivated_without_replacement(db_session):
    admin = create_admin(db_session)
    promotion_type = create_promotion_type(db_session, admin)
    plan = create_plan(db_session, admin, promotion_type)

    deactivated = service.update_promotion_plan_status(
        db_session,
        plan_id=plan.id,
        is_active=False,
    )

    assert deactivated.is_active is False


def test_inactive_promotion_type_rejects_plan_creation(db_session):
    admin = create_admin(db_session)
    promotion_type = create_promotion_type(db_session, admin)

    service.update_promotion_type_status(
        db_session,
        promotion_type_id=promotion_type.id,
        is_active=False,
    )

    with pytest.raises(service.InactivePromotionTypeError):
        create_plan(db_session, admin, promotion_type)

    assert service.list_promotion_plans(db_session) == []


def test_inactive_promotion_type_rejects_historical_plan_reactivation(
    db_session,
):
    admin = create_admin(db_session)
    promotion_type = create_promotion_type(db_session, admin)
    plan = create_plan(db_session, admin, promotion_type)

    service.update_promotion_plan_status(
        db_session,
        plan_id=plan.id,
        is_active=False,
    )
    service.update_promotion_type_status(
        db_session,
        promotion_type_id=promotion_type.id,
        is_active=False,
    )

    with pytest.raises(service.InactivePromotionTypeError):
        service.update_promotion_plan_status(
            db_session,
            plan_id=plan.id,
            is_active=True,
        )

    assert db_session.get(PromotionPlan, plan.id).is_active is False


def test_missing_promotion_type_and_plan_are_rejected(db_session):
    with pytest.raises(service.PromotionTypeNotFoundError):
        service.update_promotion_type_status(
            db_session,
            promotion_type_id=uuid4(),
            is_active=False,
        )

    with pytest.raises(service.PromotionPlanNotFoundError):
        service.update_promotion_plan_status(
            db_session,
            plan_id=uuid4(),
            is_active=False,
        )
