from sqlalchemy.exc import IntegrityError

from app.modules.payments.models import PaymentConfig, PaymentConfigAudit
from app.modules.users.models import User


def create_admin(db_session):
    admin = User(
        full_name="Test Admin",
        phone_number="+251900000001",
        password_hash="test-hash",
        is_admin=True,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def test_payment_config_can_be_created(db_session):
    config = PaymentConfig(
        id=1,
        payment_window_hours=24,
        max_payment_attempts=3,
    )
    db_session.add(config)
    db_session.commit()

    assert config.id == 1
    assert config.payment_window_hours == 24
    assert config.max_payment_attempts == 3


def test_payment_config_rejects_another_global_configuration(db_session):
    db_session.add(
        PaymentConfig(
            id=1,
            payment_window_hours=24,
            max_payment_attempts=3,
        )
    )
    db_session.commit()

    db_session.add(
        PaymentConfig(
            id=2,
            payment_window_hours=48,
            max_payment_attempts=5,
        )
    )

    try:
        db_session.commit()
    except IntegrityError:
        db_session.rollback()
    else:
        raise AssertionError("A second global configuration was accepted")


def test_payment_config_rejects_non_positive_values(db_session):
    db_session.add(
        PaymentConfig(
            id=1,
            payment_window_hours=0,
            max_payment_attempts=3,
        )
    )

    try:
        db_session.commit()
    except IntegrityError:
        db_session.rollback()
    else:
        raise AssertionError("A non-positive payment window was accepted")


def test_payment_config_audit_can_be_created(db_session):
    admin = create_admin(db_session)

    audit = PaymentConfigAudit(
        payment_window_hours_before=24,
        payment_window_hours_after=48,
        max_payment_attempts_before=3,
        max_payment_attempts_after=5,
        reason="Adjust payment policy",
        changed_by=admin.id,
    )

    db_session.add(audit)
    db_session.commit()

    assert audit.id is not None
    assert audit.payment_window_hours_before == 24
    assert audit.payment_window_hours_after == 48
    assert audit.max_payment_attempts_before == 3
    assert audit.max_payment_attempts_after == 5
    assert audit.reason == "Adjust payment policy"
    assert audit.changed_by == admin.id
    assert audit.changed_at is not None
