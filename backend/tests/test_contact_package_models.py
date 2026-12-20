from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.modules.payments.models import ContactPackage, ContactPackagePlan
from app.modules.users.models import User


def create_admin(db_session):
    admin = User(
        full_name="Contact Package Admin",
        phone_number="+251900000021",
        password_hash="test-hash",
        is_admin=True,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def create_package(db_session, admin):
    package = ContactPackage(
        code="starter",
        display_name="Starter",
        display_order=1,
        created_by=admin.id,
    )
    db_session.add(package)
    db_session.flush()
    return package


def create_plan(db_session, package, admin, **overrides):
    values = {
        "package_id": package.id,
        "version": 1,
        "amount": Decimal("99.00"),
        "currency": "ETB",
        "contact_slots": 5,
        "access_duration_days": 30,
        "is_active": True,
        "created_by": admin.id,
    }
    values.update(overrides)
    plan = ContactPackagePlan(**values)
    db_session.add(plan)
    return plan


def test_contact_package_plan_can_be_created(db_session):
    admin = create_admin(db_session)
    package = create_package(db_session, admin)

    plan = create_plan(db_session, package, admin)
    db_session.commit()

    assert plan.version == 1
    assert plan.amount == Decimal("99.00")
    assert plan.contact_slots == 5
    assert plan.access_duration_days == 30


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("version", 0),
        ("amount", Decimal("0.00")),
        ("amount", Decimal("-1.00")),
        ("contact_slots", 0),
        ("access_duration_days", 0),
    ],
)
def test_contact_package_plan_rejects_invalid_terms(
    db_session,
    field,
    value,
):
    admin = create_admin(db_session)
    package = create_package(db_session, admin)

    create_plan(db_session, package, admin, **{field: value})

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_contact_package_plan_rejects_invalid_currency(db_session):
    admin = create_admin(db_session)
    package = create_package(db_session, admin)

    create_plan(db_session, package, admin, currency="usd")

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_package_cannot_have_duplicate_plan_version(db_session):
    admin = create_admin(db_session)
    package = create_package(db_session, admin)

    create_plan(db_session, package, admin)
    db_session.commit()
    create_plan(db_session, package, admin)

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_package_cannot_have_multiple_active_plan_versions(db_session):
    admin = create_admin(db_session)
    package = create_package(db_session, admin)

    create_plan(db_session, package, admin)
    db_session.commit()
    create_plan(db_session, package, admin, version=2)

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_package_may_have_no_active_plans_and_multiple_inactive_versions(db_session):
    admin = create_admin(db_session)
    package = create_package(db_session, admin)

    create_plan(db_session, package, admin, is_active=False)
    create_plan(
        db_session,
        package,
        admin,
        version=2,
        is_active=False,
    )
    db_session.commit()
