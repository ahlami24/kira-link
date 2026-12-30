"""Administrator MFA storage: constraints, triggers and migration guards."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.modules.users.models import (
    AdminEnrollmentGrant,
    AuthAttempt,
    AuthSession,
    RefreshToken,
    SecurityAuditEvent,
    User,
)

REVISION = "c1d2e3f4a5b6"
PARENT = "81933a132b0a"
NEW_TABLES = {"admin_enrollment_grants", "auth_attempts", "security_audit_events"}


def _digest() -> str:
    return uuid.uuid4().hex * 2


def _user(db, *, is_admin=True, **values) -> User:
    user = User(
        full_name="Admin",
        phone_number=f"+2519{uuid.uuid4().int % 10**8:08d}",
        password_hash="not-a-real-hash",
        is_admin=is_admin,
        **values,
    )
    db.add(user)
    db.commit()
    return user


def _grant(user, **values) -> AdminEnrollmentGrant:
    now = datetime.now(UTC)
    return AdminEnrollmentGrant(
        **{
            "user_id": user.id,
            "token_hash": _digest(),
            "issued_at": now,
            "expires_at": now + timedelta(minutes=15),
            "operator_identifier": "operator",
            **values,
        }
    )


def _rejected(db, instance):
    db.add(instance)
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def _event(**values) -> SecurityAuditEvent:
    return SecurityAuditEvent(
        **{
            "action": "grant_issued",
            "target_identifier": str(uuid.uuid4()),
            "actor_identifier": "operator",
            **values,
        }
    )


# Model constraints (SQLite)


def test_only_one_live_grant_per_administrator(db_session):
    admin = _user(db_session)
    db_session.add(_grant(admin))
    db_session.commit()

    _rejected(db_session, _grant(admin))


def test_expired_grant_still_counts_as_live(db_session):
    admin = _user(db_session)
    past = datetime.now(UTC) - timedelta(days=1)
    db_session.add(
        _grant(admin, issued_at=past, expires_at=past + timedelta(minutes=15))
    )
    db_session.commit()

    _rejected(db_session, _grant(admin))


def test_consumed_and_revoked_grants_do_not_block_new_ones(db_session):
    admin = _user(db_session)
    now = datetime.now(UTC)
    for end_state in ("consumed_at", "consumed_at", "revoked_at", "revoked_at"):
        db_session.add(_grant(admin, **{end_state: now}))
        db_session.commit()

    db_session.add(_grant(admin))
    db_session.commit()

    assert db_session.query(AdminEnrollmentGrant).count() == 5


def test_revoking_the_previous_grant_allows_a_new_one(db_session):
    admin = _user(db_session)
    previous = _grant(admin)
    db_session.add(previous)
    db_session.commit()

    previous.revoked_at = datetime.now(UTC)
    db_session.flush()
    db_session.add(_grant(admin))
    db_session.commit()


@pytest.mark.parametrize(
    "overrides",
    [
        {"token_hash": "a-plaintext-grant-token"},
        {"operator_identifier": "  "},
        {"expires_at": datetime(2000, 1, 1, tzinfo=UTC)},
        {"consumed_at": datetime.now(UTC), "revoked_at": datetime.now(UTC)},
    ],
)
def test_invalid_grant_is_rejected(db_session, overrides):
    _rejected(db_session, _grant(_user(db_session), **overrides))


def test_grant_token_hash_is_unique(db_session):
    first = _grant(_user(db_session))
    db_session.add(first)
    db_session.commit()

    _rejected(db_session, _grant(_user(db_session), token_hash=first.token_hash))


@pytest.mark.parametrize(
    "overrides",
    [
        {"bucket_type": "other"},
        {"outcome": "other"},
        {"bucket_key_hash": "+251911000000"},
    ],
)
def test_invalid_auth_attempt_is_rejected(db_session, overrides):
    values = {
        "bucket_type": "password_account",
        "bucket_key_hash": _digest(),
        "outcome": "failure",
        **overrides,
    }

    _rejected(db_session, AuthAttempt(**values))


def test_auth_attempts_have_no_foreign_keys():
    assert not AuthAttempt.__table__.foreign_keys


@pytest.mark.parametrize("field", ["action", "target_identifier", "actor_identifier"])
def test_blank_audit_field_is_rejected(db_session, field):
    _rejected(db_session, _event(**{field: " "}))


# Triggers and downgrade guards (PostgreSQL built by migrations)


@pytest.fixture
def migrated(pg_migrated):
    engine, alembic = pg_migrated
    result = alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    return engine, alembic


def _access(db, user):
    """Give a user a session, a refresh token and a live grant."""
    later = datetime.now(UTC) + timedelta(days=1)
    auth_session = AuthSession(user_id=user.id, expires_at=later)
    db.add(auth_session)
    db.flush()
    token = RefreshToken(
        session_id=auth_session.id, token_hash=_digest(), expires_at=later
    )
    grant = _grant(user, started_session_id=auth_session.id)
    db.add_all([token, grant])
    db.commit()
    return auth_session, token, grant


def _revoked(db, *rows):
    for row in rows:
        db.refresh(row)
    return [row.revoked_at is not None for row in rows]


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE security_audit_events SET action = 'changed'",
        "DELETE FROM security_audit_events",
        "TRUNCATE security_audit_events",
    ],
)
def test_audit_events_cannot_be_changed(migrated, statement):
    engine, _ = migrated
    with Session(engine) as db:
        db.add(_event())
        db.commit()

        with pytest.raises(DBAPIError, match="cannot be updated or deleted"):
            db.execute(text(statement))
        db.rollback()

        assert db.scalars(select(SecurityAuditEvent.action)).all() == ["grant_issued"]


def test_demotion_revokes_only_that_administrators_access(migrated):
    engine, _ = migrated
    with Session(engine, expire_on_commit=False) as db:
        demoted, other = _user(db), _user(db)
        demoted_access = _access(db, demoted)
        other_access = _access(db, other)

        demoted.is_admin = False
        db.commit()

        assert _revoked(db, *demoted_access) == [True, True, True]
        assert demoted_access[0].revoke_reason == "admin_demoted"
        assert _revoked(db, *other_access) == [False, False, False]

        demoted.is_admin = True
        db.commit()
        assert _revoked(db, *demoted_access) == [True, True, True]


def test_plain_sql_demotion_fires_from_another_search_path(migrated):
    engine, _ = migrated
    with Session(engine, expire_on_commit=False) as db:
        admin = _user(db)
        access = _access(db, admin)
        schema = db.scalar(text("SELECT current_schema()"))
        db.commit()

        db.execute(text("SET search_path TO pg_catalog"))
        db.execute(
            text(f'UPDATE "{schema}".users SET is_admin = false WHERE id = :id'),
            {"id": admin.id},
        )
        db.execute(text(f'SET search_path TO "{schema}"'))
        db.commit()

        assert _revoked(db, *access) == [True, True, True]


def test_demotion_is_undone_with_its_transaction(migrated):
    engine, _ = migrated
    with Session(engine, expire_on_commit=False) as db:
        admin = _user(db)
        access = _access(db, admin)

        admin.is_admin = False
        db.flush()
        db.rollback()

        assert _revoked(db, *access) == [False, False, False]


@pytest.mark.parametrize(
    ("was_admin", "change"),
    [
        (True, "status = 'suspended'"),
        (True, "is_admin = true"),
        (False, "is_admin = false"),
    ],
)
def test_other_updates_do_not_revoke_access(migrated, was_admin, change):
    engine, _ = migrated
    with Session(engine, expire_on_commit=False) as db:
        user = _user(db, is_admin=was_admin)
        access = _access(db, user)

        db.execute(text(f"UPDATE users SET {change}"))
        db.commit()

        assert _revoked(db, *access) == [False, False, False]


def test_concurrent_live_grants_leave_exactly_one(migrated):
    engine, _ = migrated
    with Session(engine, expire_on_commit=False) as db:
        admin = _user(db)

    def insert_grant():
        with Session(engine) as db:
            db.add(_grant(admin))
            try:
                db.commit()
            except IntegrityError:
                return "rejected"
        return "ok"

    with Session(engine) as first:
        first.add(_grant(admin))
        first.flush()
        with ThreadPoolExecutor(max_workers=1) as pool:
            second = pool.submit(insert_grant)
            first.commit()
            assert second.result(timeout=15) == "rejected"


def test_deleting_a_session_unbinds_its_grant(migrated):
    engine, _ = migrated
    with Session(engine, expire_on_commit=False) as db:
        auth_session, _, grant = _access(db, _user(db))

        db.execute(text("DELETE FROM auth_sessions"))
        db.commit()
        db.refresh(grant)

        assert grant.started_session_id is None


def test_downgrade_and_upgrade_round_trip(migrated):
    engine, alembic = migrated

    assert alembic("downgrade", PARENT).returncode == 0
    assert not NEW_TABLES & set(inspect(engine).get_table_names())

    result = alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    assert NEW_TABLES <= set(inspect(engine).get_table_names())


def _enrolled_fields():
    return {
        "totp_secret_encrypted": "ciphertext",
        "totp_enabled_at": datetime.now(UTC),
        "totp_last_counter": 1,
    }


@pytest.mark.parametrize(
    ("values", "message"),
    [
        (_enrolled_fields(), "active TOTP enrollments"),
        ({"status": "deleted"}, "deleted accounts"),
    ],
)
@pytest.mark.parametrize("target", [PARENT, "base"])
def test_downgrade_refuses_to_lose_protected_state(migrated, values, message, target):
    engine, alembic = migrated
    with Session(engine) as db:
        _user(db, **values)

    result = alembic("downgrade", target)

    assert result.returncode != 0
    assert message in result.stderr
    assert NEW_TABLES <= set(inspect(engine).get_table_names())
    with engine.connect() as connection:
        version = connection.scalar(text("SELECT version_num FROM alembic_version"))
        assert version == REVISION
        assert connection.scalar(text("SELECT count(*) FROM users")) == 1


def _pending_fields():
    return {
        "totp_pending_secret_encrypted": "pending-ciphertext",
        "totp_pending_secret_created_at": datetime.now(UTC),
    }


def _pending(db, user):
    db.refresh(user)
    return (
        user.totp_pending_secret_encrypted,
        user.totp_pending_secret_created_at,
    )


def test_demotion_clears_only_that_administrators_pending_totp(migrated):
    engine, _ = migrated
    with Session(engine, expire_on_commit=False) as db:
        demoted = _user(db, **_pending_fields())
        other = _user(db, **_pending_fields())

        demoted.is_admin = False
        db.commit()

        assert _pending(db, demoted) == (None, None)
        assert None not in _pending(db, other)


def test_rolled_back_demotion_keeps_pending_totp(migrated):
    engine, _ = migrated
    with Session(engine, expire_on_commit=False) as db:
        admin = _user(db, **_pending_fields())
        before = _pending(db, admin)

        admin.is_admin = False
        db.flush()
        assert _pending(db, admin) == (None, None)
        db.rollback()

        assert _pending(db, admin) == before


@pytest.mark.parametrize("target", [PARENT, "base"])
def test_downgrade_refuses_while_audit_events_exist(migrated, target):
    engine, alembic = migrated
    with Session(engine) as db:
        db.add(_event())
        db.commit()

    result = alembic("downgrade", target)

    assert result.returncode != 0
    assert "security audit events" in result.stderr
    assert NEW_TABLES <= set(inspect(engine).get_table_names())
    with engine.connect() as connection:
        version = connection.scalar(text("SELECT version_num FROM alembic_version"))
        assert version == REVISION
        events = connection.scalar(text("SELECT count(*) FROM security_audit_events"))
        assert events == 1
