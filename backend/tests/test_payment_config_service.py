import pytest

from app.modules.payments.models import PaymentConfig, PaymentConfigAudit
from app.modules.payments.service import (
    PaymentConfigNoChangesError,
    PaymentConfigNotFoundError,
    get_payment_config,
    update_payment_config,
)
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


def create_payment_config(db_session):
    config = PaymentConfig(
        id=1,
        payment_window_hours=24,
        max_payment_attempts=3,
    )
    db_session.add(config)
    db_session.commit()
    return config


def test_get_payment_config(db_session):
    create_payment_config(db_session)

    config = get_payment_config(db_session)

    assert config.id == 1
    assert config.payment_window_hours == 24
    assert config.max_payment_attempts == 3


def test_get_payment_config_when_missing(db_session):
    with pytest.raises(PaymentConfigNotFoundError):
        get_payment_config(db_session)


def test_update_payment_config_successfully(db_session):
    admin = create_admin(db_session)
    create_payment_config(db_session)

    config = update_payment_config(
        db_session,
        payment_window_hours=48,
        max_payment_attempts=5,
        reason="Adjust payment policy",
        admin_id=admin.id,
    )

    assert config.payment_window_hours == 48
    assert config.max_payment_attempts == 5
    assert config.updated_by == admin.id

    audit = db_session.query(PaymentConfigAudit).one()

    assert audit.payment_window_hours_before == 24
    assert audit.payment_window_hours_after == 48
    assert audit.max_payment_attempts_before == 3
    assert audit.max_payment_attempts_after == 5
    assert audit.reason == "Adjust payment policy"
    assert audit.changed_by == admin.id
    assert audit.changed_at is not None


def test_update_payment_config_with_only_one_setting(db_session):
    admin = create_admin(db_session)
    create_payment_config(db_session)

    config = update_payment_config(
        db_session,
        payment_window_hours=48,
        max_payment_attempts=None,
        reason="Increase payment window",
        admin_id=admin.id,
    )

    assert config.payment_window_hours == 48
    assert config.max_payment_attempts == 3

    audit = db_session.query(PaymentConfigAudit).one()

    assert audit.payment_window_hours_before == 24
    assert audit.payment_window_hours_after == 48
    assert audit.max_payment_attempts_before == 3
    assert audit.max_payment_attempts_after == 3


def test_update_payment_config_rejects_no_changes(db_session):
    admin = create_admin(db_session)
    create_payment_config(db_session)

    with pytest.raises(PaymentConfigNoChangesError):
        update_payment_config(
            db_session,
            payment_window_hours=24,
            max_payment_attempts=3,
            reason="No actual change",
            admin_id=admin.id,
        )

    assert db_session.query(PaymentConfigAudit).count() == 0


def test_update_payment_config_when_missing(db_session):
    admin = create_admin(db_session)

    with pytest.raises(PaymentConfigNotFoundError):
        update_payment_config(
            db_session,
            payment_window_hours=48,
            max_payment_attempts=None,
            reason="Update configuration",
            admin_id=admin.id,
        )
