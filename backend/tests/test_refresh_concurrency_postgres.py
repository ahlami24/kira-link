"""PostgreSQL locking tests: refresh tokens, login and account status.

The ``pg`` fixture in conftest.py provides an isolated schema and skips these
tests when TEST_POSTGRES_URL is not set.
"""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest
from sqlalchemy import select, text

from app.core.security import hash_password
from app.modules.users import service
from app.modules.users.models import (
    AccountStatusAudit,
    AuthAttempt,
    AuthSession,
    RefreshToken,
    User,
)
from app.modules.users.rate_limit import RateLimitedError
from app.modules.users.schemas import UserLogin, UserRegister

PHONE = "+251911000001"
PASSWORD = "password123"


def _register_and_login(sessions):
    with sessions() as db:
        user = service.register_user(
            db,
            UserRegister(full_name="Test", phone_number=PHONE, password=PASSWORD),
        )
        tokens = service.login_user(
            db, UserLogin(phone_number=PHONE, password=PASSWORD)
        )
    return user.id, tokens["refresh_token"]


def _attempt_refresh(sessions, token):
    with sessions() as db:
        try:
            service.refresh_access_tokens(db, token)
        except service.InvalidRefreshTokenError as exc:
            return str(exc)
    return "ok"


def _wait_for_blocked(sessions, application_name, expected):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        with sessions() as db:
            blocked = db.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE application_name = :name AND wait_event_type = 'Lock'"
                ),
                {"name": application_name},
            )
        if blocked == expected:
            return
        time.sleep(0.05)
    pytest.fail(f"Expected {expected} blocked connections.")


@contextmanager
def _user_row_locked(sessions, user_id):
    with sessions() as db:
        db.execute(select(User).where(User.id == user_id).with_for_update())
        yield db


def test_concurrent_refresh_with_same_token_succeeds_only_once(pg):
    sessions, name = pg
    user_id, token = _register_and_login(sessions)

    with ThreadPoolExecutor(max_workers=2) as pool:
        # Both requests read the unused token, then queue on the user lock.
        with _user_row_locked(sessions, user_id):
            futures = [pool.submit(_attempt_refresh, sessions, token) for _ in range(2)]
            _wait_for_blocked(sessions, name, 2)
        results = sorted(future.result(timeout=15) for future in futures)

    assert results == ["Refresh token reuse detected.", "ok"]

    with sessions() as db:
        auth_session = db.scalars(select(AuthSession)).one()
        tokens = db.scalars(select(RefreshToken)).all()

    assert auth_session.revoke_reason == "refresh_token_reuse"
    assert auth_session.revoked_at is not None
    assert len(tokens) == 2
    assert all(item.revoked_at is not None for item in tokens)


def test_refresh_sees_session_revoked_while_waiting_for_lock(pg):
    sessions, name = pg
    user_id, token = _register_and_login(sessions)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with _user_row_locked(sessions, user_id) as blocker:
            future = pool.submit(_attempt_refresh, sessions, token)
            _wait_for_blocked(sessions, name, 1)
            auth_session = blocker.scalars(select(AuthSession)).one()
            auth_session.revoked_at = datetime.now(UTC)
            blocker.commit()
        result = future.result(timeout=15)

    assert result == "Invalid or expired refresh token."

    with sessions() as db:
        assert len(db.scalars(select(RefreshToken)).all()) == 1


def _register_admin(sessions):
    with sessions() as db:
        admin = service.register_user(
            db,
            UserRegister(
                full_name="Admin", phone_number="+251911000002", password=PASSWORD
            ),
        )
        admin.is_admin = True
        db.commit()
    return admin


def _register_user(sessions):
    with sessions() as db:
        return service.register_user(
            db,
            UserRegister(full_name="Test", phone_number=PHONE, password=PASSWORD),
        ).id


def _attempt_login(sessions):
    with sessions() as db:
        try:
            return service.login_user(
                db, UserLogin(phone_number=PHONE, password=PASSWORD)
            )
        except service.InvalidCredentialsError as exc:
            return str(exc)


@pytest.mark.parametrize("new_status", ["suspended", "deleted"])
def test_login_rechecks_status_after_waiting_for_user_lock(pg, new_status):
    sessions, name = pg
    admin = _register_admin(sessions)
    user_id = _register_user(sessions)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with _user_row_locked(sessions, user_id) as blocker:
            # Login has read the user as active and is now waiting.
            future = pool.submit(_attempt_login, sessions)
            _wait_for_blocked(sessions, name, 1)
            service.change_account_status(
                blocker,
                target_user_id=user_id,
                actor=admin,
                new_status=new_status,
                reason="Race test",
            )
        result = future.result(timeout=15)

    assert result == "Incorrect phone number or password."

    with sessions() as db:
        assert db.scalars(select(AuthSession)).all() == []
        assert db.scalars(select(RefreshToken)).all() == []


def test_suspension_waits_for_login_and_revokes_its_session(pg, monkeypatch):
    sessions, name = pg
    admin = _register_admin(sessions)
    user_id = _register_user(sessions)
    inside_login = threading.Event()
    finish_login = threading.Event()
    create_refresh_token = service.create_refresh_token

    def paused_create_refresh_token():
        inside_login.set()
        assert finish_login.wait(timeout=10)
        return create_refresh_token()

    monkeypatch.setattr(service, "create_refresh_token", paused_create_refresh_token)

    def set_status(new_status):
        with sessions() as db:
            service.change_account_status(
                db,
                target_user_id=user_id,
                actor=admin,
                new_status=new_status,
                reason="Race test",
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        try:
            login = pool.submit(_attempt_login, sessions)
            assert inside_login.wait(timeout=10)
            suspension = pool.submit(set_status, "suspended")
            _wait_for_blocked(sessions, name, 1)
        finally:
            finish_login.set()
        tokens = login.result(timeout=15)
        suspension.result(timeout=15)

    set_status("active")

    with sessions() as db:
        assert db.scalars(select(AuthSession)).one().revoked_at is not None

    assert _attempt_refresh(sessions, tokens["refresh_token"]) != "ok"


@pytest.mark.parametrize("new_status", ["suspended", "deleted"])
def test_mutual_admin_status_changes_do_not_deadlock(pg, new_status):
    sessions, name = pg
    admins = []
    for phone in ("+251911000002", "+251911000003"):
        with sessions() as db:
            admin = service.register_user(
                db,
                UserRegister(full_name="Admin", phone_number=phone, password=PASSWORD),
            )
            admin.is_admin = True
            db.commit()
            service.login_user(db, UserLogin(phone_number=phone, password=PASSWORD))
        admins.append(admin)

    def change(actor, target):
        with sessions() as db:
            try:
                service.change_account_status(
                    db,
                    target_user_id=target.id,
                    actor=actor,
                    new_status=new_status,
                    reason="Race test",
                )
            except service.AdminAuthorizationError:
                return "refused"
        return "ok"

    first, second = admins
    with ThreadPoolExecutor(max_workers=2) as pool:
        # Hold both rows so that both calls are in flight at the same time.
        with sessions() as blocker:
            blocker.execute(
                select(User)
                .where(User.id.in_([first.id, second.id]))
                .order_by(User.id)
                .with_for_update()
            )
            futures = [
                pool.submit(change, first, second),
                pool.submit(change, second, first),
            ]
            _wait_for_blocked(sessions, name, 2)
        results = sorted(future.result(timeout=15) for future in futures)

    assert results == ["ok", "refused"]

    with sessions() as db:
        users = {user.id: user for user in db.scalars(select(User))}
        audit = db.scalars(select(AccountStatusAudit)).one()
        auth_sessions = db.scalars(select(AuthSession)).all()

    assert users[audit.actor_user_id].status == "active"
    assert users[audit.target_user_id].status == new_status
    assert audit.actor_user_id != audit.target_user_id
    for auth_session in auth_sessions:
        revoked = auth_session.revoked_at is not None
        assert revoked is (auth_session.user_id == audit.target_user_id)


def _login_once(sessions, password):
    with sessions() as db:
        try:
            service.login_user(
                db,
                UserLogin(phone_number=PHONE, password=password),
                source="203.0.113.1",
            )
        except service.InvalidCredentialsError:
            return "invalid"
        except RateLimitedError:
            return "limited"
    return "ok"


def test_parallel_wrong_passwords_cannot_exceed_the_limit(pg):
    sessions, _ = pg
    _register_user(sessions)

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(
            pool.map(lambda _: _login_once(sessions, "wrong-password"), range(20))
        )

    assert sorted(results) == ["invalid"] * 5 + ["limited"] * 15
    with sessions() as db:
        outcomes = db.scalars(select(AuthAttempt.outcome)).all()
    assert outcomes == ["failure"] * 15


def test_login_rejects_a_password_changed_after_it_was_verified(pg):
    sessions, name = pg
    user_id = _register_user(sessions)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with _user_row_locked(sessions, user_id) as blocker:
            # Login has verified the old password and is waiting for the lock.
            future = pool.submit(_login_once, sessions, PASSWORD)
            _wait_for_blocked(sessions, name, 1)
            user = blocker.get(User, user_id)
            user.password_hash = hash_password("replacement-password")
            blocker.commit()
        assert future.result(timeout=15) == "invalid"

    with sessions() as db:
        assert db.scalars(select(AuthSession)).all() == []
        assert set(db.scalars(select(AuthAttempt.outcome))) == {"failure"}


def test_failed_attempt_is_visible_to_other_connections(pg):
    sessions, _ = pg
    _register_user(sessions)

    assert _login_once(sessions, "wrong-password") == "invalid"

    with sessions() as db:
        assert set(db.scalars(select(AuthAttempt.outcome))) == {"failure"}
