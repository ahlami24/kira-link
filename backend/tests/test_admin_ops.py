"""Operator commands and account recovery (service level, SQLite)."""

import hashlib
import logging
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.security import verify_password
from app.modules.users import admin_ops, service
from app.modules.users.admin_ops import (
    AdminOperationError,
    create_admin,
    issue_enrollment_grant,
    reset_admin_mfa,
    reset_admin_password,
)
from app.modules.users.models import (
    AdminEnrollmentGrant,
    AuthSession,
    RefreshToken,
    SecurityAuditEvent,
    User,
)
from app.modules.users.schemas import UserLogin, UserRegister

PHONE = "+251911000001"
PASSWORD = "original-password-SENTINEL"
NEW_PASSWORD = "replacement-password-SENTINEL"


def _data(phone=PHONE):
    return UserRegister(full_name="Admin", phone_number=phone, password=PASSWORD)


def _admin(db, phone=PHONE):
    return create_admin(db, admin_data=_data(phone), operator="Hana")


def _login(db, password=PASSWORD, phone=PHONE):
    return service.login_user(db, UserLogin(phone_number=phone, password=password))


def _enroll(db, user):
    user.totp_secret_encrypted = "ciphertext-SENTINEL"
    user.totp_enabled_at = datetime.now(UTC)
    user.totp_last_counter = 7
    db.commit()


def _set_pending(db, user):
    user.totp_pending_secret_encrypted = "pending-SENTINEL"
    user.totp_pending_secret_created_at = datetime.now(UTC)
    db.commit()


def _grants(db):
    db.expire_all()
    return db.scalars(
        select(AdminEnrollmentGrant).order_by(AdminEnrollmentGrant.issued_at)
    ).all()


def _live(db):
    return [g for g in _grants(db) if g.consumed_at is None and g.revoked_at is None]


def _actions(db):
    return sorted(db.scalars(select(SecurityAuditEvent.action)))


def _all_revoked(db):
    db.expire_all()
    rows = [
        *db.scalars(select(AuthSession)),
        *db.scalars(select(RefreshToken)),
    ]
    assert rows
    return all(row.revoked_at is not None for row in rows)


def _snapshot(db):
    """Everything an operator command can change."""
    db.expire_all()
    return {
        model.__tablename__: sorted(
            str([getattr(row, column.key) for column in model.__table__.columns])
            for row in db.scalars(select(model))
        )
        for model in (
            User,
            AuthSession,
            RefreshToken,
            AdminEnrollmentGrant,
            SecurityAuditEvent,
        )
    }


# create-admin


def test_create_admin(db_session):
    user = _admin(db_session)

    assert user.is_admin and user.status == "active"
    assert user.totp_secret_encrypted is None
    assert verify_password(PASSWORD, user.password_hash)
    assert _grants(db_session) == []
    (event,) = db_session.scalars(select(SecurityAuditEvent)).all()
    assert event.action == "admin_created"
    assert event.actor_identifier == "operator:Hana"
    assert event.target_identifier == str(user.id)


@pytest.mark.parametrize("is_admin", [False, True])
def test_create_admin_never_promotes_an_existing_account(db_session, is_admin):
    user = service.register_user(db_session, _data())
    user.is_admin = is_admin
    db_session.commit()
    before = _snapshot(db_session)

    with pytest.raises(AdminOperationError, match="already exists"):
        _admin(db_session)

    assert _snapshot(db_session) == before


@pytest.mark.parametrize("operator", ["", "   ", "a\nb", "x" * 101])
def test_invalid_operator_name_is_refused(db_session, operator):
    with pytest.raises(AdminOperationError, match="Operator name"):
        create_admin(db_session, admin_data=_data(), operator=operator)

    assert db_session.scalars(select(User)).all() == []


# issue-enrollment-grant


def test_grant_is_random_hashed_and_expires_in_fifteen_minutes(db_session):
    user = _admin(db_session)

    token = issue_enrollment_grant(db_session, phone_number=PHONE, operator="Hana")

    (grant,) = _grants(db_session)
    assert len(token) == 43  # 32 random bytes, URL-safe
    assert grant.token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert grant.expires_at - grant.issued_at == timedelta(minutes=15)
    assert grant.user_id == user.id
    assert grant.started_session_id is None
    assert token not in str(_snapshot(db_session))


def test_a_new_grant_revokes_the_previous_one(db_session):
    user = _admin(db_session)
    first = issue_enrollment_grant(db_session, phone_number=PHONE, operator="Hana")
    _set_pending(db_session, user)

    second = issue_enrollment_grant(db_session, phone_number=PHONE, operator="Hana")

    assert first != second
    old, new = _grants(db_session)
    assert old.revoked_at is not None and new.revoked_at is None
    assert user.totp_pending_secret_encrypted is None


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"is_admin": False}, "No administrator"),
        ({"status": "suspended"}, "not active"),
        ({"status": "deleted"}, "deleted"),
    ],
)
def test_grant_is_refused_for_ineligible_accounts(db_session, change, message):
    user = _admin(db_session)
    for name, value in change.items():
        setattr(user, name, value)
    db_session.commit()

    with pytest.raises(AdminOperationError, match=message):
        issue_enrollment_grant(db_session, phone_number=PHONE, operator="Hana")

    assert _grants(db_session) == []


def test_grant_is_refused_when_mfa_is_enrolled(db_session):
    _enroll(db_session, _admin(db_session))

    with pytest.raises(AdminOperationError, match="already enrolled"):
        issue_enrollment_grant(db_session, phone_number=PHONE, operator="Hana")


# reset-admin-mfa


def test_reset_mfa_clears_secrets_revokes_access_and_issues_a_grant(db_session):
    user = _admin(db_session)
    _login(db_session)
    _enroll(db_session, user)
    _set_pending(db_session, user)

    token = reset_admin_mfa(db_session, phone_number=PHONE, operator="Hana")

    assert _all_revoked(db_session)
    assert [
        user.totp_secret_encrypted,
        user.totp_enabled_at,
        user.totp_last_counter,
        user.totp_pending_secret_encrypted,
        user.totp_pending_secret_created_at,
    ] == [None] * 5
    (grant,) = _live(db_session)
    assert grant.token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert "mfa_reset" in _actions(db_session)
    assert db_session.scalars(select(AuthSession.revoke_reason)).all() == ["mfa_reset"]
    assert verify_password(PASSWORD, user.password_hash)


def test_reset_mfa_works_without_security_keys(db_session, monkeypatch):
    _enroll(db_session, _admin(db_session))
    monkeypatch.setattr(settings, "TOTP_ENCRYPTION_KEY", None)
    monkeypatch.setattr(settings, "AUTH_ATTEMPT_HASH_KEY", None)

    assert reset_admin_mfa(db_session, phone_number=PHONE, operator="Hana")


def test_reset_mfa_of_a_suspended_admin_issues_no_grant(db_session):
    user = _admin(db_session)
    _enroll(db_session, user)
    user.status = "suspended"
    db_session.commit()

    assert reset_admin_mfa(db_session, phone_number=PHONE, operator="Hana") is None
    assert user.totp_secret_encrypted is None
    assert _live(db_session) == []


# reset-admin-password


def test_reset_password_revokes_access_and_keeps_mfa(db_session):
    user = _admin(db_session)
    old_tokens = _login(db_session)
    issue_enrollment_grant(db_session, phone_number=PHONE, operator="Hana")
    _set_pending(db_session, user)
    _enroll(db_session, user)

    reset_admin_password(
        db_session, phone_number=PHONE, new_password=NEW_PASSWORD, operator="Hana"
    )

    assert _all_revoked(db_session)
    assert _live(db_session) == []
    assert user.totp_pending_secret_encrypted is None
    assert user.totp_secret_encrypted == "ciphertext-SENTINEL"
    assert user.totp_last_counter == 7
    with pytest.raises(service.InvalidRefreshTokenError):
        service.refresh_access_tokens(db_session, old_tokens["refresh_token"])
    with pytest.raises(service.InvalidCredentialsError):
        _login(db_session)
    assert _login(db_session, NEW_PASSWORD)
    assert "password_reset" in _actions(db_session)


@pytest.mark.parametrize("password", ["short", "x" * 129])
def test_reset_password_validates_the_new_password(db_session, password):
    _admin(db_session)

    with pytest.raises(AdminOperationError, match="8 to 128") as refused:
        reset_admin_password(
            db_session, phone_number=PHONE, new_password=password, operator="Hana"
        )

    assert password not in str(refused.value)


def test_recovery_commands_refuse_ordinary_users(db_session):
    service.register_user(db_session, _data())

    with pytest.raises(AdminOperationError):
        reset_admin_mfa(db_session, phone_number=PHONE, operator="Hana")
    with pytest.raises(AdminOperationError):
        reset_admin_password(
            db_session, phone_number=PHONE, new_password=NEW_PASSWORD, operator="H"
        )


# Suspension and deletion


@pytest.mark.parametrize("new_status", ["suspended", "deleted"])
def test_status_change_revokes_only_that_accounts_grant(db_session, new_status):
    actor = _admin(db_session)
    target = _admin(db_session, "+251911000002")
    for phone in (PHONE, "+251911000002"):
        issue_enrollment_grant(db_session, phone_number=phone, operator="Hana")

    service.change_account_status(
        db_session,
        target_user_id=target.id,
        actor=actor,
        new_status=new_status,
        reason="Test",
    )

    assert [grant.user_id for grant in _live(db_session)] == [actor.id]


# Rollback and secrecy


@pytest.mark.parametrize("command", ["create", "grant", "reset-mfa", "reset-password"])
def test_a_failed_command_changes_nothing(db_session, monkeypatch, command):
    if command != "create":
        user = _admin(db_session)
        _login(db_session)
        if command == "reset-mfa":
            _enroll(db_session, user)
        else:
            issue_enrollment_grant(db_session, phone_number=PHONE, operator="H")
    before = _snapshot(db_session)

    def fail(*args, **kwargs):
        raise RuntimeError("audit storage failed")

    monkeypatch.setattr(admin_ops, "add_audit_event", fail)
    run = {
        "create": lambda: _admin(db_session),
        "grant": lambda: issue_enrollment_grant(
            db_session, phone_number=PHONE, operator="H"
        ),
        "reset-mfa": lambda: reset_admin_mfa(
            db_session, phone_number=PHONE, operator="H"
        ),
        "reset-password": lambda: reset_admin_password(
            db_session, phone_number=PHONE, new_password=NEW_PASSWORD, operator="H"
        ),
    }[command]

    with pytest.raises(RuntimeError):
        run()

    assert _snapshot(db_session) == before


def test_audit_events_and_logs_hold_no_secrets(db_session, caplog):
    caplog.set_level(logging.DEBUG)
    user = _admin(db_session)
    first = issue_enrollment_grant(db_session, phone_number=PHONE, operator="Hana")
    _enroll(db_session, user)
    second = reset_admin_mfa(db_session, phone_number=PHONE, operator="Hana")
    reset_admin_password(
        db_session, phone_number=PHONE, new_password=NEW_PASSWORD, operator="Hana"
    )

    audit = str(_snapshot(db_session)["security_audit_events"])
    secrets_used = [
        PASSWORD,
        NEW_PASSWORD,
        first,
        second,
        user.password_hash,
        "ciphertext-SENTINEL",
        *(grant.token_hash for grant in _grants(db_session)),
    ]
    for secret in secrets_used:
        assert secret not in audit
        assert secret not in caplog.text
