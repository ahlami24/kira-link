import pytest
from sqlalchemy.exc import IntegrityError

from app.modules.payments.models import PaymentMethod
from app.modules.users.models import User


def create_user(db_session):
    user = User(
        full_name="Test Admin",
        phone_number="+251900000001",
        password_hash="test-hash",
        is_admin=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


def create_payment_method(db_session, user, **overrides):
    values = {
        "name": "Telebirr",
        "code": "telebirr",
        "instructions": "Send the payment to the displayed account.",
        "created_by": user.id,
    }
    values.update(overrides)

    method = PaymentMethod(**values)
    db_session.add(method)
    return method


def test_payment_method_can_be_created(db_session):
    user = create_user(db_session)

    method = create_payment_method(db_session, user)
    db_session.commit()

    assert method.id is not None
    assert method.name == "Telebirr"
    assert method.code == "telebirr"
    assert method.instructions == "Send the payment to the displayed account."
    assert method.is_active is True
    assert method.created_by == user.id
    assert method.created_at is not None
    assert method.updated_at is not None


def test_payment_method_code_must_be_unique(db_session):
    user = create_user(db_session)

    create_payment_method(db_session, user)
    db_session.commit()

    create_payment_method(
        db_session,
        user,
        name="Telebirr Alternative",
    )

    with pytest.raises(IntegrityError):
        db_session.commit()


@pytest.mark.parametrize(
    "field",
    ["name", "code", "instructions", "created_by"],
)
def test_payment_method_requires_mandatory_fields(db_session, field):
    user = create_user(db_session)

    create_payment_method(
        db_session,
        user,
        **{field: None},
    )

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_inactive_payment_method_is_preserved(db_session):
    user = create_user(db_session)

    method = create_payment_method(db_session, user)
    db_session.commit()

    method.is_active = False
    db_session.commit()

    db_session.refresh(method)

    assert method.is_active is False
    assert method.name == "Telebirr"
    assert method.code == "telebirr"
