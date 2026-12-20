from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.modules.payments import service
from app.modules.payments.models import ContactPackage, ContactPackagePlan
from app.modules.users.models import User


@pytest.fixture
def admin(db_session):
    user = User(
        full_name="Contact Package Admin",
        phone_number="+251900000022",
        password_hash="test-hash",
        is_admin=True,
    )
    db_session.add(user)
    db_session.commit()
    return user


def create_package(db_session, admin, *, code="starter"):
    return service.create_contact_package(
        db_session,
        code=code,
        display_name="Starter",
        display_order=1,
        admin_id=admin.id,
    )


def create_plan(db_session, package, admin, **overrides):
    values = {
        "amount": Decimal("99.00"),
        "currency": "ETB",
        "contact_slots": 5,
        "access_duration_days": 30,
    }
    values.update(overrides)
    return service.create_contact_package_plan(
        db_session,
        package_id=package.id,
        admin_id=admin.id,
        **values,
    )


def test_create_plan_versions_atomically_replace_active_plan(db_session, admin):
    package = create_package(db_session, admin)

    first_plan = create_plan(db_session, package, admin)
    second_plan = create_plan(
        db_session,
        package,
        admin,
        amount=Decimal("149.00"),
        contact_slots=10,
    )

    assert first_plan.version == 1
    assert first_plan.is_active is False
    assert second_plan.version == 2
    assert second_plan.is_active is True
    assert first_plan.amount == Decimal("99.00")
    assert first_plan.contact_slots == 5


def test_activating_historical_plan_deactivates_current_plan(db_session, admin):
    package = create_package(db_session, admin)
    first_plan = create_plan(db_session, package, admin)
    second_plan = create_plan(db_session, package, admin)

    activated_plan = service.update_contact_package_plan_status(
        db_session,
        plan_id=first_plan.id,
        is_active=True,
    )

    assert activated_plan.is_active is True
    assert db_session.get(ContactPackagePlan, second_plan.id).is_active is False
    assert activated_plan.amount == Decimal("99.00")


def test_deactivation_can_leave_package_without_an_active_plan(db_session, admin):
    package = create_package(db_session, admin)
    plan = create_plan(db_session, package, admin)

    service.update_contact_package_plan_status(
        db_session,
        plan_id=plan.id,
        is_active=False,
    )

    assert (
        db_session.scalar(
            select(ContactPackagePlan).where(
                ContactPackagePlan.package_id == package.id,
                ContactPackagePlan.is_active.is_(True),
            )
        )
        is None
    )


def test_failed_new_version_rolls_back_previous_deactivation(db_session, admin):
    package = create_package(db_session, admin)
    current_plan = create_plan(db_session, package, admin)

    with pytest.raises(service.ContactPackageConflictError):
        create_plan(db_session, package, admin, amount=Decimal("-1.00"))

    db_session.expire_all()
    current_plan = db_session.get(ContactPackagePlan, current_plan.id)
    plans = db_session.scalars(
        select(ContactPackagePlan).where(ContactPackagePlan.package_id == package.id)
    ).all()

    assert current_plan.is_active is True
    assert len(plans) == 1


def test_missing_package_and_plan_errors(db_session, admin):
    with pytest.raises(service.ContactPackageNotFoundError):
        create_plan(
            db_session,
            ContactPackage(id=uuid4()),
            admin,
        )

    with pytest.raises(service.ContactPackagePlanNotFoundError):
        service.update_contact_package_plan_status(
            db_session,
            plan_id=uuid4(),
            is_active=True,
        )


def test_package_metadata_updates_do_not_change_stable_code(db_session, admin):
    package = create_package(db_session, admin)

    updated = service.update_contact_package(
        db_session,
        package_id=package.id,
        display_name="Updated Starter",
        display_order=2,
    )

    assert updated.code == "starter"
    assert updated.display_name == "Updated Starter"
    assert updated.display_order == 2
