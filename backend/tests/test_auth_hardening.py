"""Login limits, security key checks and validation-error scrubbing."""

import logging
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import select

from app.core.config import Settings, settings
from app.core.database import get_db
from app.core.secrets_check import (
    SecurityConfigurationError,
    verify_security_configuration,
)
from app.main import app
from app.modules.users import service
from app.modules.users.models import AuthAttempt, AuthSession
from app.modules.users.rate_limit import (
    PENDING_ATTEMPT_TTL,
    RateLimitedError,
    add_totp_attempt,
    check_totp_limit,
    hash_bucket,
    record_outcome,
    reserve_password_attempt,
)
from app.modules.users.schemas import UserLogin, UserRegister
from app.modules.users.totp import encrypt_totp_secret, generate_totp_secret

PHONE = "+251911000001"
PASSWORD = "correct-password-123"
NOW = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)


@pytest.fixture
def client(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def _register(db, phone=PHONE):
    return service.register_user(
        db, UserRegister(full_name="Test", phone_number=phone, password=PASSWORD)
    )


def _login(db, *, phone=PHONE, password=PASSWORD, source="203.0.113.1"):
    return service.login_user(
        db, UserLogin(phone_number=phone, password=password), source=source
    )


def _fail(db, *, at, phone=PHONE, source="203.0.113.1"):
    ids = reserve_password_attempt(db, phone_number=phone, source=source, now=at)
    record_outcome(db, ids, "failure")
    db.commit()


def _wait(db, *, at, phone=PHONE, source="203.0.113.1"):
    """Seconds a new attempt must wait; 0 if allowed (and then succeeded)."""
    try:
        ids = reserve_password_attempt(db, phone_number=phone, source=source, now=at)
    except RateLimitedError as exc:
        return exc.retry_after
    record_outcome(db, ids, "success")
    db.commit()
    return 0


def _outcomes(db):
    return sorted(db.scalars(select(AuthAttempt.outcome)))


# Password limits


def test_delay_starts_after_five_failures_and_doubles_to_a_cap(db_session):
    at = NOW
    for _ in range(4):
        _fail(db_session, at=at)
    assert _wait(db_session, at=at) == 0

    for minutes in (1, 2, 4, 8, 15, 15):
        _fail(db_session, at=at)
        assert _wait(db_session, at=at) == minutes * 60
        at += timedelta(minutes=minutes)
        assert _wait(db_session, at=at) == 0


def test_delay_is_forgotten_after_a_day(db_session):
    for _ in range(5):
        _fail(db_session, at=NOW)

    assert _wait(db_session, at=NOW) == 60
    assert _wait(db_session, at=NOW + timedelta(hours=24)) == 0


def test_account_limit_covers_all_sources(db_session):
    for number in range(20):
        _fail(db_session, at=NOW, source=f"198.51.100.{number}")

    assert _wait(db_session, at=NOW, source="192.0.2.1") == 3600
    assert _wait(db_session, at=NOW + timedelta(hours=1), source="192.0.2.1") == 0


def test_source_limit_covers_all_accounts(db_session):
    for number in range(100):
        _fail(db_session, at=NOW, phone=f"+2519{number:08d}")

    assert _wait(db_session, at=NOW, phone="+251922000000") == 3600
    assert _wait(db_session, at=NOW, source="192.0.2.1") == 0


def test_refused_requests_do_not_extend_the_limit(db_session):
    for _ in range(5):
        _fail(db_session, at=NOW)
    for second in range(30):
        assert _wait(db_session, at=NOW + timedelta(seconds=second)) > 0

    assert _wait(db_session, at=NOW + timedelta(minutes=1)) == 0


def test_successful_logins_do_not_count_as_failures(db_session):
    _register(db_session)

    for _ in range(25):
        _login(db_session)

    assert set(_outcomes(db_session)) == {"success"}


def test_abandoned_pending_attempts_expire(db_session):
    for _ in range(5):
        reserve_password_attempt(
            db_session, phone_number=PHONE, source="203.0.113.1", now=NOW
        )

    assert _wait(db_session, at=NOW) == 60
    assert _wait(db_session, at=NOW + PENDING_ATTEMPT_TTL) == 0


@pytest.mark.parametrize("phone", [PHONE, "+251911999999"])
def test_known_and_unknown_accounts_are_limited_alike(client, db_session, phone):
    _register(db_session)
    body = {"phone_number": phone, "password": "wrong-password"}

    statuses = [client.post("/auth/login", json=body).status_code for _ in range(6)]

    assert statuses == [401] * 5 + [429]
    response = client.post("/auth/login", json=body)
    assert 0 < int(response.headers["Retry-After"]) <= 60
    assert response.json() == {"detail": "Too many attempts. Try again later."}


def test_limited_account_is_refused_even_with_the_right_password(db_session):
    _register(db_session)
    for _ in range(5):
        with pytest.raises(service.InvalidCredentialsError):
            _login(db_session, password="wrong-password")

    with pytest.raises(RateLimitedError):
        _login(db_session)


def test_inactive_account_attempt_counts_as_a_failure(db_session):
    user = _register(db_session)
    user.status = "suspended"
    db_session.commit()

    with pytest.raises(service.InvalidCredentialsError):
        _login(db_session)

    assert _outcomes(db_session) == ["failure"] * 3


def test_no_raw_values_are_stored(db_session):
    _register(db_session)
    _login(db_session, source="203.0.113.77")

    stored = " ".join(
        f"{row.bucket_type} {row.bucket_key_hash}"
        for row in db_session.scalars(select(AuthAttempt))
    )

    for raw in (PHONE, "203.0.113.77", PASSWORD):
        assert raw not in stored
    assert hash_bucket("password_account", PHONE) in stored


def test_bucket_hashes_depend_on_key_and_type(monkeypatch):
    first = hash_bucket("password_account", PHONE)

    assert hash_bucket("password_source", PHONE) != first
    monkeypatch.setattr(settings, "AUTH_ATTEMPT_HASH_KEY", SecretStr("y" * 40))
    assert hash_bucket("password_account", PHONE) != first


def test_totp_limit_is_five_per_rolling_day(db_session):
    user_id = uuid.uuid4()
    for _ in range(4):
        add_totp_attempt(db_session, user_id=user_id, outcome="failure", now=NOW)
    add_totp_attempt(db_session, user_id=user_id, outcome="success", now=NOW)
    db_session.flush()
    check_totp_limit(db_session, user_id=user_id, now=NOW)

    add_totp_attempt(db_session, user_id=user_id, outcome="failure", now=NOW)
    db_session.flush()

    with pytest.raises(RateLimitedError) as refused:
        check_totp_limit(db_session, user_id=user_id, now=NOW + timedelta(hours=1))
    assert refused.value.retry_after == 23 * 3600
    check_totp_limit(db_session, user_id=user_id, now=NOW + timedelta(hours=24))


# Security keys


def _settings(**values):
    return Settings(
        _env_file=None,
        DATABASE_URL="sqlite://",
        JWT_SECRET_KEY="j" * 48,
        **values,
    )


@pytest.mark.parametrize(
    "values",
    [
        {"TOTP_ENCRYPTION_KEY": "not-a-fernet-key-SENTINEL"},
        {"AUTH_ATTEMPT_HASH_KEY": "short-SENTINEL"},
        {"AUTH_ATTEMPT_HASH_KEY": "j" * 48},
    ],
)
def test_bad_keys_are_rejected_without_being_printed(values):
    with pytest.raises(ValidationError) as rejected:
        _settings(**values)

    for value in values.values():
        assert value not in str(rejected.value)


def test_empty_keys_load_as_missing():
    loaded = _settings(TOTP_ENCRYPTION_KEY="", AUTH_ATTEMPT_HASH_KEY="")

    assert loaded.TOTP_ENCRYPTION_KEY is None
    assert loaded.AUTH_ATTEMPT_HASH_KEY is None


@pytest.mark.parametrize("name", ["TOTP_ENCRYPTION_KEY", "AUTH_ATTEMPT_HASH_KEY"])
def test_startup_fails_without_a_key(monkeypatch, name):
    monkeypatch.setattr(settings, name, None)

    with pytest.raises(SecurityConfigurationError, match=name):
        with TestClient(app):
            pass


def test_application_starts_with_both_keys():
    with TestClient(app) as started:
        assert started.get("/health").status_code == 200


@pytest.mark.parametrize(
    "column", ["totp_secret_encrypted", "totp_pending_secret_encrypted"]
)
@pytest.mark.parametrize("damage", ["wrong-key", "corrupted"])
def test_startup_fails_on_an_undecryptable_secret(
    db_session, monkeypatch, column, damage
):
    user = _register(db_session)
    encrypted = encrypt_totp_secret(generate_totp_secret())
    if column == "totp_secret_encrypted":
        user.totp_enabled_at = NOW
        user.totp_last_counter = 1
    else:
        user.totp_pending_secret_created_at = NOW
    setattr(user, column, encrypted)
    db_session.commit()
    verify_security_configuration(db_session)

    if damage == "wrong-key":
        monkeypatch.setattr(
            settings, "TOTP_ENCRYPTION_KEY", SecretStr(Fernet.generate_key().decode())
        )
    else:
        setattr(user, column, "corrupted-SENTINEL")
        db_session.commit()

    with pytest.raises(SecurityConfigurationError) as failed:
        verify_security_configuration(db_session)

    assert failed.value.__cause__ is None
    assert encrypted not in str(failed.value)
    assert "SENTINEL" not in str(failed.value)


def test_login_fails_closed_without_the_hash_key(client, db_session, monkeypatch):
    _register(db_session)
    monkeypatch.setattr(settings, "AUTH_ATTEMPT_HASH_KEY", None)

    response = client.post(
        "/auth/login", json={"phone_number": PHONE, "password": PASSWORD}
    )

    assert response.status_code == 503
    assert db_session.scalars(select(AuthSession)).all() == []


# Validation errors and leaks

SECRET = "SENTINEL-secret-value"


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/auth/login", {"password": SECRET}),
        ("/auth/login", {"phone_number": SECRET, "password": SECRET}),
        ("/auth/login", {"phone_number": PHONE, "password": SECRET, SECRET: 1}),
        ("/auth/login", {"phone_number": PHONE, "password": {"nested": SECRET}}),
        ("/auth/register", {"password": SECRET, "email": SECRET}),
        ("/auth/register", {"password": [SECRET]}),
        ("/auth/refresh", {"refresh_token": SECRET * 20}),
        ("/auth/refresh", {"token": SECRET}),
    ],
)
def test_authentication_validation_errors_never_echo_input(client, path, body):
    response = client.post(path, json=body)

    assert response.status_code == 422
    assert SECRET not in response.text
    for error in response.json()["detail"]:
        assert set(error) == {"type", "loc", "msg"}
        assert error["msg"]


def test_malformed_json_is_not_echoed(client):
    response = client.post(
        "/auth/login",
        content=f'{{"password": "{SECRET}"',
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422
    assert SECRET not in response.text


def test_useful_validation_messages_are_kept(client):
    response = client.post(
        "/auth/login", json={"phone_number": "12", "password": PASSWORD}
    )

    (error,) = response.json()["detail"]
    assert error["loc"] == ["body", "phone_number"]
    assert "phone number" in error["msg"]


def test_scrubbing_applies_behind_a_path_prefix(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        response = TestClient(app, root_path="/api").post(
            "/auth/login", json={"password": SECRET}
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert SECRET not in response.text


def test_other_routes_keep_their_error_format(client):
    response = client.get("/listings/not-a-uuid")

    assert response.status_code == 422
    assert response.json()["detail"][0]["input"] == "not-a-uuid"


def test_secrets_do_not_reach_the_logs(client, db_session, caplog):
    _register(db_session)
    caplog.set_level(logging.DEBUG)

    client.post("/auth/login", json={"phone_number": PHONE, "password": SECRET})
    client.post("/auth/login", json={"password": SECRET})

    assert SECRET not in caplog.text
    assert settings.AUTH_ATTEMPT_HASH_KEY.get_secret_value() not in caplog.text
