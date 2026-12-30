"""Enrollment and verification locking on PostgreSQL."""

import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pyotp
import pytest
from sqlalchemy import select, text

from app.core.security import decode_access_token
from app.modules.users import admin_ops, mfa_service, service
from app.modules.users.models import (
    AdminEnrollmentGrant,
    AuthAttempt,
    AuthSession,
    RefreshToken,
    User,
)
from app.modules.users.schemas import UserLogin, UserRegister

PHONE = "+251911000001"
PASSWORD = "admin-password-123"


def _wait_for_blocked(sessions, name, expected):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        with sessions() as db:
            blocked = db.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE application_name = :name AND wait_event_type = 'Lock'"
                ),
                {"name": name},
            )
        if blocked == expected:
            return
        time.sleep(0.05)
    pytest.fail(f"Expected {expected} blocked connections.")


def _admin(sessions):
    with sessions() as db:
        return admin_ops.create_admin(
            db,
            admin_data=UserRegister(
                full_name="Admin", phone_number=PHONE, password=PASSWORD
            ),
            operator="Hana",
        ).id


def _login(sessions):
    with sessions() as db:
        tokens = service.login_user(
            db, UserLogin(phone_number=PHONE, password=PASSWORD)
        )
    payload = decode_access_token(tokens["access_token"])
    with sessions() as db:
        session_id = db.get(AuthSession, uuid.UUID(payload["sid"])).id
    return session_id, tokens["refresh_token"]


def _pending(sessions, user_id, session_id):
    with sessions() as db:
        grant = admin_ops.issue_enrollment_grant(
            db, phone_number=PHONE, operator="Hana"
        )
    with sessions() as db:
        uri, _ = mfa_service.start_enrollment(
            db,
            user_id=user_id,
            session_id=session_id,
            password=PASSWORD,
            grant_token=grant,
            source="203.0.113.1",
        )
    return grant, pyotp.parse_uri(uri)


def _run(sessions, function, **kwargs):
    with sessions() as db:
        try:
            function(db, **kwargs)
        except mfa_service.InvalidTotpCodeError:
            return "bad-code"
        except mfa_service.MfaSessionError:
            return "session"
        except mfa_service.MfaDeniedError:
            return "denied"
        except service.InvalidRefreshTokenError:
            return "refresh-refused"
    return "ok"


def _behind_user_lock(sessions, name, user_id, calls, then=None):
    """Start calls in order while the user row is held, then release it."""
    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        with sessions() as blocker:
            blocker.execute(select(User).where(User.id == user_id).with_for_update())
            futures = []
            for number, call in enumerate(calls, start=1):
                futures.append(pool.submit(call))
                _wait_for_blocked(sessions, name, number)
            if then:
                then(blocker)
        return [future.result(timeout=15) for future in futures]


def _live_sessions(sessions):
    with sessions() as db:
        return db.scalars(
            select(AuthSession).where(AuthSession.revoked_at.is_(None))
        ).all()


def test_concurrent_confirmation_succeeds_once(pg):
    sessions, name = pg
    user_id = _admin(sessions)
    session_id, _ = _login(sessions)
    grant, totp = _pending(sessions, user_id, session_id)

    def confirm():
        return _run(
            sessions,
            mfa_service.confirm_enrollment,
            user_id=user_id,
            session_id=session_id,
            grant_token=grant,
            code=totp.now(),
        )

    results = _behind_user_lock(sessions, name, user_id, [confirm, confirm])

    assert sorted(results) == ["ok", "session"]
    (live,) = _live_sessions(sessions)
    assert live.admin_mfa_verified_at is not None
    with sessions() as db:
        tokens = db.scalars(
            select(RefreshToken).where(RefreshToken.revoked_at.is_(None))
        ).all()
        assert [token.session_id for token in tokens] == [live.id]


def test_one_code_cannot_verify_two_sessions(pg):
    sessions, name = pg
    user_id = _admin(sessions)
    first_session, _ = _login(sessions)
    grant, totp = _pending(sessions, user_id, first_session)
    with sessions() as db:
        mfa_service.confirm_enrollment(
            db,
            user_id=user_id,
            session_id=first_session,
            grant_token=grant,
            code=totp.now(),
        )
    pending_sessions = [_login(sessions)[0] for _ in range(2)]
    code = totp.at(int(time.time()) + 30)

    calls = [
        lambda session_id=session_id: _run(
            sessions,
            mfa_service.verify_totp,
            user_id=user_id,
            session_id=session_id,
            code=code,
        )
        for session_id in pending_sessions
    ]
    results = _behind_user_lock(sessions, name, user_id, calls)

    assert sorted(results) == ["bad-code", "ok"]
    with sessions() as db:
        failures = db.scalars(
            select(AuthAttempt).where(
                AuthAttempt.bucket_type == "totp_account",
                AuthAttempt.outcome == "failure",
            )
        ).all()
    assert len(failures) == 1


def test_parallel_wrong_codes_cannot_exceed_the_limit(pg):
    sessions, _ = pg
    user_id = _admin(sessions)
    session_id, _ = _login(sessions)
    grant, totp = _pending(sessions, user_id, session_id)
    valid = {totp.at(int(time.time()) + step * 30) for step in range(-2, 4)}
    wrong = next(f"{n:06d}" for n in range(10) if f"{n:06d}" not in valid)

    def confirm(_):
        with sessions() as db:
            try:
                mfa_service.confirm_enrollment(
                    db,
                    user_id=user_id,
                    session_id=session_id,
                    grant_token=grant,
                    code=wrong,
                )
            except mfa_service.InvalidTotpCodeError:
                return "bad-code"
            except mfa_service.RateLimitedError:
                return "limited"
        return "ok"

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = sorted(pool.map(confirm, range(15)))

    assert results == ["bad-code"] * 5 + ["limited"] * 10


@pytest.mark.parametrize("winner", ["refresh", "confirm"])
def test_confirmation_racing_refresh(pg, winner):
    sessions, name = pg
    user_id = _admin(sessions)
    session_id, refresh_token = _login(sessions)
    grant, totp = _pending(sessions, user_id, session_id)
    calls = {
        "confirm": lambda: _run(
            sessions,
            mfa_service.confirm_enrollment,
            user_id=user_id,
            session_id=session_id,
            grant_token=grant,
            code=totp.now(),
        ),
        "refresh": lambda: _run(
            sessions, service.refresh_access_tokens, raw_refresh_token=refresh_token
        ),
    }
    loser = "confirm" if winner == "refresh" else "refresh"

    results = _behind_user_lock(sessions, name, user_id, [calls[winner], calls[loser]])

    assert results == (
        ["ok", "ok"] if winner == "refresh" else ["ok", "refresh-refused"]
    )
    (live,) = _live_sessions(sessions)
    assert live.id != session_id


def test_logout_after_mfa_rotation_revokes_only_replacement_lineage(pg):
    sessions, _ = pg
    user_id = _admin(sessions)
    original_session_id, _ = _login(sessions)
    other_device_session_id, _ = _login(sessions)
    grant, totp = _pending(sessions, user_id, original_session_id)

    with sessions() as db:
        mfa_service.confirm_enrollment(
            db,
            user_id=user_id,
            session_id=original_session_id,
            grant_token=grant,
            code=totp.now(),
        )

    with sessions() as db:
        original = db.get(AuthSession, original_session_id)
        replacement_id = original.replaced_by_session_id
        assert replacement_id is not None

    with sessions() as db:
        service.logout_session(
            db,
            user_id=user_id,
            session_id=original_session_id,
        )

    with sessions() as db:
        original = db.get(AuthSession, original_session_id)
        replacement = db.get(AuthSession, replacement_id)
        other_device = db.get(AuthSession, other_device_session_id)

        assert original.revoked_at is not None
        assert replacement.revoked_at is not None
        assert replacement.revoke_reason == "logout"
        assert other_device.revoked_at is None

        live_tokens = db.scalars(
            select(RefreshToken).where(RefreshToken.revoked_at.is_(None))
        ).all()
        assert {token.session_id for token in live_tokens} == {other_device_session_id}


@pytest.mark.parametrize("change", ["logout", "password-reset"])
def test_confirmation_waiting_behind_revocation_is_refused(pg, change):
    sessions, name = pg
    user_id = _admin(sessions)
    session_id, _ = _login(sessions)
    other_device_session_id, _ = _login(sessions)
    grant, totp = _pending(sessions, user_id, session_id)

    def revoke(blocker):
        if change == "password-reset":
            admin_ops.reset_admin_password(
                blocker,
                phone_number=PHONE,
                new_password="replacement-password",
                operator="Hana",
            )
        else:
            service.logout_session(
                blocker,
                user_id=user_id,
                session_id=session_id,
            )

    results = _behind_user_lock(
        sessions,
        name,
        user_id,
        [
            lambda: _run(
                sessions,
                mfa_service.confirm_enrollment,
                user_id=user_id,
                session_id=session_id,
                grant_token=grant,
                code=totp.now(),
            )
        ],
        then=revoke,
    )

    assert results == ["session"]

    live_ids = {session.id for session in _live_sessions(sessions)}
    if change == "logout":
        assert live_ids == {other_device_session_id}
    else:
        assert live_ids == set()

    with sessions() as db:
        assert db.get(User, user_id).totp_secret_encrypted is None
        assert db.scalars(select(AdminEnrollmentGrant.consumed_at)).one() is None
