"""Enrollment and TOTP verification through the HTTP routes (SQLite)."""

import logging
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pyotp
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app.core.config import settings
from app.core.database import get_db
from app.core.security import decode_access_token
from app.main import app
from app.modules.users import admin_ops, mfa_service, service
from app.modules.users.models import (
    AdminEnrollmentGrant,
    AuthAttempt,
    AuthSession,
    RefreshToken,
    SecurityAuditEvent,
)
from app.modules.users.schemas import UserRegister

PHONE = "+251911000001"
PASSWORD = "admin-password-SENTINEL"


@pytest.fixture
def client(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def admin(db_session):
    return admin_ops.create_admin(
        db_session,
        admin_data=UserRegister(
            full_name="Admin", phone_number=PHONE, password=PASSWORD
        ),
        operator="Hana",
    )


def _grant(db):
    return admin_ops.issue_enrollment_grant(db, phone_number=PHONE, operator="Hana")


def _login(client):
    response = client.post(
        "/auth/login", json={"phone_number": PHONE, "password": PASSWORD}
    )
    assert response.status_code == 200
    return response.json()


def _post(client, tokens, path, **body):
    return client.post(
        f"/auth/mfa/{path}",
        json=body,
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )


def _start(client, tokens, grant, password=PASSWORD):
    return _post(client, tokens, "enroll/start", grant=grant, password=password)


def _secret(response):
    assert response.status_code == 200, response.text
    query = parse_qs(urlparse(response.json()["provisioning_uri"]).query)
    return query["secret"][0]


def _code(secret, steps=0):
    return pyotp.TOTP(secret).at(int(time.time()) + steps * 30)


def _wrong_code(secret):
    valid = {_code(secret, steps) for steps in (-2, -1, 0, 1, 2)}
    return next(f"{n:06d}" for n in range(10) if f"{n:06d}" not in valid)


def _enroll(client, db):
    tokens = _login(client)
    grant = _grant(db)
    secret = _secret(_start(client, tokens, grant))
    code = _code(secret)
    response = _post(client, tokens, "enroll/confirm", grant=grant, code=code)
    assert response.status_code == 200, response.text
    return secret, code, tokens, response.json()


def _session(db, tokens):
    db.expire_all()
    session_id = decode_access_token(tokens["access_token"])["sid"]
    return next(s for s in db.scalars(select(AuthSession)) if str(s.id) == session_id)


def _actions(db):
    return list(db.scalars(select(SecurityAuditEvent.action)))


def _totp_outcomes(db):
    return sorted(
        db.scalars(
            select(AuthAttempt.outcome).where(AuthAttempt.bucket_type == "totp_account")
        )
    )


def _state(db, admin):
    db.refresh(admin)
    grant = db.scalars(
        select(AdminEnrollmentGrant).order_by(AdminEnrollmentGrant.issued_at.desc())
    ).first()
    db.refresh(grant)
    return (
        admin.totp_secret_encrypted,
        admin.totp_last_counter,
        admin.totp_pending_secret_encrypted,
        grant.consumed_at,
    )


# Start


def test_start_binds_the_grant_and_stores_an_encrypted_pending_secret(
    client, db_session, admin
):
    tokens = _login(client)
    grant = _grant(db_session)

    response = _start(client, tokens, grant)

    secret = _secret(response)
    assert response.headers["Cache-Control"] == "no-store"
    db_session.refresh(admin)
    assert secret not in admin.totp_pending_secret_encrypted
    assert admin.totp_pending_secret_created_at is not None
    assert admin.totp_secret_encrypted is None
    row = db_session.scalars(select(AdminEnrollmentGrant)).one()
    assert row.started_session_id == _session(db_session, tokens).id
    assert "enrollment_started" in _actions(db_session)


def test_same_session_may_restart_but_another_may_not(client, db_session, admin):
    first, other = _login(client), _login(client)
    grant = _grant(db_session)
    old_secret = _secret(_start(client, first, grant))

    assert _start(client, other, grant).status_code == 403
    new_secret = _secret(_start(client, first, grant))

    assert new_secret != old_secret
    response = _post(
        client, other, "enroll/confirm", grant=grant, code=_code(new_secret)
    )
    assert response.status_code == 403


@pytest.mark.parametrize("case", ["password", "grant", "expired", "superseded"])
def test_start_refuses_bad_credentials_alike(client, db_session, admin, case):
    tokens = _login(client)
    grant = _grant(db_session)
    password = PASSWORD
    if case == "password":
        password = "wrong-password"
    elif case == "grant":
        grant = "x" * 43
    elif case == "expired":
        row = db_session.scalars(select(AdminEnrollmentGrant)).one()
        row.issued_at = datetime.now(UTC) - timedelta(hours=1)
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db_session.commit()
    else:
        _grant(db_session)

    response = _start(client, tokens, grant, password)

    assert response.status_code == 403
    assert response.json() == {"detail": "Enrollment could not be authorized."}
    db_session.refresh(admin)
    assert admin.totp_pending_secret_encrypted is None


def test_start_password_guesses_are_limited(client, db_session, admin):
    tokens = _login(client)
    grant = _grant(db_session)

    statuses = [
        _start(client, tokens, grant, "wrong-password").status_code for _ in range(6)
    ]

    assert statuses == [403] * 5 + [429]
    assert _start(client, tokens, grant).status_code == 429


def test_non_admins_and_anonymous_callers_are_refused(client, db_session):
    service.register_user(
        db_session,
        UserRegister(full_name="User", phone_number=PHONE, password=PASSWORD),
    )
    tokens = _login(client)

    assert _start(client, tokens, "x" * 43).status_code == 403
    assert _post(client, tokens, "verify", code="123456").status_code == 403
    assert client.post("/auth/mfa/verify", json={"code": "123456"}).status_code == 401


def test_enrolled_admin_cannot_start_again(client, db_session, admin):
    _, _, _, tokens = _enroll(client, db_session)
    grant = "x" * 43

    assert _start(client, tokens, grant).status_code == 403


# Confirm and rotation


def test_confirmation_activates_mfa_and_rotates_the_session(client, db_session, admin):
    secret, _, old, new = _enroll(client, db_session)

    db_session.refresh(admin)
    assert admin.totp_secret_encrypted is not None
    assert admin.totp_enabled_at is not None
    assert admin.totp_last_counter is not None
    assert admin.totp_pending_secret_encrypted is None
    assert admin.totp_pending_secret_created_at is None
    assert db_session.scalars(select(AdminEnrollmentGrant.consumed_at)).one()

    old_session, new_session = _session(db_session, old), _session(db_session, new)
    assert old_session.revoke_reason == "mfa_enrolled"
    assert old_session.admin_mfa_verified_at is None
    assert new_session.admin_mfa_verified_at is not None
    assert new_session.revoked_at is None
    assert new_session.expires_at == old_session.expires_at
    token = db_session.scalars(
        select(RefreshToken).where(RefreshToken.session_id == new_session.id)
    ).one()
    assert token.expires_at == old_session.expires_at

    def me(tokens):
        headers = {"Authorization": f"Bearer {tokens['access_token']}"}
        return client.get("/auth/me", headers=headers).status_code

    def refresh(tokens):
        body = {"refresh_token": tokens["refresh_token"]}
        return client.post("/auth/refresh", json=body)

    assert me(old) == 401 and me(new) == 200
    assert refresh(old).status_code == 401
    refreshed = refresh(new).json()
    again = _session(db_session, refreshed)
    assert again.id == new_session.id
    assert again.expires_at == old_session.expires_at
    assert "mfa_enrolled" in _actions(db_session)


def test_wrong_code_is_persisted_and_changes_nothing(client, db_session, admin):
    tokens = _login(client)
    grant = _grant(db_session)
    secret = _secret(_start(client, tokens, grant))
    before = _state(db_session, admin)

    response = _post(
        client, tokens, "enroll/confirm", grant=grant, code=_wrong_code(secret)
    )

    assert response.status_code == 400
    db_session.rollback()  # anything uncommitted would disappear here
    assert _totp_outcomes(db_session) == ["failure"]
    assert _state(db_session, admin) == before
    assert _session(db_session, tokens).revoked_at is None


def test_fifth_failure_locks_out_even_the_right_code(client, db_session, admin):
    tokens = _login(client)
    grant = _grant(db_session)
    secret = _secret(_start(client, tokens, grant))
    wrong = _wrong_code(secret)

    statuses = [
        _post(client, tokens, "enroll/confirm", grant=grant, code=wrong).status_code
        for _ in range(5)
    ]
    refused = _post(client, tokens, "enroll/confirm", grant=grant, code=_code(secret))

    assert statuses == [400] * 5
    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) > 23 * 3600
    assert _totp_outcomes(db_session) == ["failure"] * 5
    assert _actions(db_session).count("mfa_limit_reached") == 1


@pytest.mark.parametrize("column", ["expired", "revoked"])
def test_confirm_refuses_an_unusable_grant(client, db_session, admin, column):
    tokens = _login(client)
    grant = _grant(db_session)
    secret = _secret(_start(client, tokens, grant))
    row = db_session.scalars(select(AdminEnrollmentGrant)).one()
    if column == "revoked":
        row.revoked_at = datetime.now(UTC)
    else:
        row.issued_at = datetime.now(UTC) - timedelta(hours=1)
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db_session.commit()

    response = _post(client, tokens, "enroll/confirm", grant=grant, code=_code(secret))

    assert response.status_code == 403
    db_session.refresh(admin)
    assert admin.totp_secret_encrypted is None


@pytest.mark.parametrize("step", ["_rotate_session", "add_audit_event"])
def test_failure_during_confirmation_rolls_everything_back(
    client, db_session, admin, monkeypatch, step
):
    tokens = _login(client)
    grant = _grant(db_session)
    secret = _secret(_start(client, tokens, grant))
    before = _state(db_session, admin)
    original = getattr(mfa_service, step)

    def fail(*args, **kwargs):
        if step == "_rotate_session":
            original(*args, **kwargs)  # fail after the session was replaced
        raise RuntimeError("injected")

    monkeypatch.setattr(mfa_service, step, fail)
    with pytest.raises(RuntimeError):
        _post(client, tokens, "enroll/confirm", grant=grant, code=_code(secret))

    assert _state(db_session, admin) == before
    assert _totp_outcomes(db_session) == []
    assert db_session.scalars(select(AuthSession)).all() == [
        _session(db_session, tokens)
    ]
    assert _session(db_session, tokens).revoked_at is None

    monkeypatch.setattr(mfa_service, step, original)
    response = _post(client, tokens, "enroll/confirm", grant=grant, code=_code(secret))
    assert response.status_code == 200


# Verification


def test_verify_accepts_a_new_code_and_rejects_replay(client, db_session, admin):
    secret, used_code, _, _ = _enroll(client, db_session)
    tokens = _login(client)

    replay = _post(client, tokens, "verify", code=used_code)
    accepted = _post(client, tokens, "verify", code=_code(secret, 1))

    assert replay.status_code == 400
    assert replay.json() == {"detail": "Invalid authentication code."}
    assert accepted.status_code == 200
    assert accepted.headers["Cache-Control"] == "no-store"
    assert _session(db_session, tokens).revoke_reason == "mfa_verified"
    new = _session(db_session, accepted.json())
    assert new.admin_mfa_verified_at is not None
    assert new.expires_at == _session(db_session, tokens).expires_at
    assert "totp_replay_rejected" in _actions(db_session)


def test_verify_requires_enrollment(client, db_session, admin):
    response = _post(client, _login(client), "verify", code="123456")

    assert response.status_code == 403
    assert _totp_outcomes(db_session) == []


@pytest.mark.parametrize("damage", ["missing-key", "wrong-key"])
def test_unreadable_secret_is_a_server_error_not_an_attempt(
    client, db_session, admin, monkeypatch, damage
):
    secret, _, _, _ = _enroll(client, db_session)
    tokens = _login(client)
    key = None if damage == "missing-key" else SecretStr(Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "TOTP_ENCRYPTION_KEY", key)

    response = _post(client, tokens, "verify", code=_code(secret, 1))

    assert response.status_code == 503
    assert _totp_outcomes(db_session) == ["success"]
    assert _session(db_session, tokens).revoked_at is None


# Leaks


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("enroll/start", {"password": "SENTINEL-pw"}),
        ("enroll/start", {"password": "short", "grant": "SENTINEL-grant"}),
        ("enroll/confirm", {"grant": "SENTINEL-grant", "code": "SENTINEL-code"}),
        ("enroll/confirm", {"code": "123456", "SENTINEL-field": 1}),
        ("verify", {"code": ["SENTINEL-code"]}),
    ],
)
def test_validation_errors_do_not_echo_input(client, admin, path, body):
    response = _post(client, _login(client), path, **body)

    assert response.status_code == 422
    assert "SENTINEL" not in response.text
    assert "123456" not in response.text


def test_no_secret_reaches_logs_audit_or_errors(client, db_session, admin, caplog):
    caplog.set_level(logging.DEBUG)
    tokens = _login(client)
    grant = _grant(db_session)
    secret = _secret(_start(client, tokens, grant))
    wrong, right = _wrong_code(secret), _code(secret)
    bad = _post(client, tokens, "enroll/confirm", grant=grant, code=wrong)
    good = _post(client, tokens, "enroll/confirm", grant=grant, code=right)
    assert good.status_code == 200

    audit = str(
        [
            (e.action, e.target_identifier, e.actor_identifier, e.details)
            for e in db_session.scalars(select(SecurityAuditEvent))
        ]
    )
    # Codes are compared only as quoted values: six digits occur in ids by chance.
    for value in (PASSWORD, grant, secret, f"'{right}'", f"'{wrong}'"):
        assert value not in audit
        assert value not in caplog.text
        assert value not in bad.text
