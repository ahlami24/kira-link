import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.security import decode_access_token, hash_refresh_token, verify_password
from app.modules.users.models import (
    AccountStatusAudit,
    AuthSession,
    RefreshToken,
)
from app.modules.users.schemas import UserLogin, UserProfileUpdate, UserRegister
from app.modules.users.service import (
    AccountNotFoundError,
    AccountProtectionError,
    AdminAuthorizationError,
    DuplicateEmailError,
    DuplicateUserError,
    EmptyProfileUpdateError,
    InvalidAccountStatusTransitionError,
    InvalidCredentialsError,
    InvalidRefreshTokenError,
    change_account_status,
    login_user,
    refresh_access_tokens,
    register_user,
    update_user_profile,
)


def _create_authenticated_session(db_session):
    user = register_user(
        db_session,
        UserRegister(
            full_name="Test User",
            phone_number="0912345678",
            password="securepass123",
        ),
    )
    tokens = login_user(
        db_session,
        UserLogin(
            phone_number="0912345678",
            password="securepass123",
        ),
    )
    return user, tokens


def test_register_user_successfully(db_session):
    user_data = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        email="user@example.com",
        password="securepass123",
    )

    user = register_user(db_session, user_data)

    assert user.phone_number == "+251912345678"
    assert user.email == "user@example.com"
    assert user.is_active is True
    assert user.is_admin is False
    assert verify_password("securepass123", user.password_hash)


def test_reject_duplicate_phone_number(db_session):
    first_user = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        password="securepass123",
    )

    second_user = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="+251912345678",
        password="anotherpass123",
    )

    register_user(db_session, first_user)

    with pytest.raises(DuplicateUserError):
        register_user(db_session, second_user)


def test_reject_duplicate_email(db_session):
    first_user = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        email="user@example.com",
        password="securepass123",
    )

    second_user = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345679",
        email="user@example.com",
        password="anotherpass123",
    )

    register_user(db_session, first_user)

    with pytest.raises(DuplicateUserError):
        register_user(db_session, second_user)


def test_register_multiple_users_without_email(db_session):
    first_user = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        password="securepass123",
    )

    second_user = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345679",
        password="anotherpass123",
    )

    first_registered = register_user(db_session, first_user)
    second_registered = register_user(db_session, second_user)

    assert first_registered.email is None
    assert second_registered.email is None
    assert first_registered.id != second_registered.id


def test_login_user_successfully(db_session):
    registration_data = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        password="securepass123",
    )
    user = register_user(db_session, registration_data)

    login_data = UserLogin(
        phone_number="+251912345678",
        password="securepass123",
    )

    tokens = login_user(db_session, login_data)
    payload = decode_access_token(tokens["access_token"])

    assert payload["sub"] == str(user.id)
    assert payload["sid"]
    assert "exp" in payload
    assert tokens["refresh_token"]

    session = db_session.query(AuthSession).filter_by(user_id=user.id).one()
    refresh_token = (
        db_session.query(RefreshToken).filter_by(session_id=session.id).one()
    )

    assert refresh_token.token_hash == hash_refresh_token(tokens["refresh_token"])
    assert refresh_token.token_hash != tokens["refresh_token"]


def test_reject_login_with_incorrect_password(db_session):
    registration_data = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        password="securepass123",
    )
    register_user(db_session, registration_data)

    login_data = UserLogin(
        phone_number="0912345678",
        password="wrongpassword",
    )

    with pytest.raises(InvalidCredentialsError) as exc:
        login_user(db_session, login_data)

    assert str(exc.value) == "Incorrect phone number or password."


def test_reject_login_with_unknown_phone_number(db_session):
    login_data = UserLogin(
        phone_number="0912345678",
        password="securepass123",
    )

    with pytest.raises(InvalidCredentialsError) as exc:
        login_user(db_session, login_data)

    assert str(exc.value) == "Incorrect phone number or password."


def test_reject_login_for_inactive_user(db_session):
    registration_data = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        password="securepass123",
    )
    user = register_user(db_session, registration_data)

    user.is_active = False
    db_session.commit()

    login_data = UserLogin(
        phone_number="0912345678",
        password="securepass123",
    )

    with pytest.raises(InvalidCredentialsError):
        login_user(db_session, login_data)


def test_update_user_full_name(db_session):
    registration_data = UserRegister(
        full_name="Old Name",
        phone_number="0912345678",
        password="securepass123",
    )
    user = register_user(db_session, registration_data)

    update_data = UserProfileUpdate(full_name="New Name")

    updated_user = update_user_profile(db_session, user, update_data)

    assert updated_user.full_name == "New Name"
    assert updated_user.phone_number == "+251912345678"


def test_update_user_email(db_session):
    registration_data = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        password="securepass123",
    )
    user = register_user(db_session, registration_data)

    update_data = UserProfileUpdate(email="NEW@EXAMPLE.COM")

    updated_user = update_user_profile(db_session, user, update_data)

    assert updated_user.email == "new@example.com"
    assert updated_user.full_name == "Abdulaziz Abdurahman"


def test_update_user_full_name_and_email(db_session):
    registration_data = UserRegister(
        full_name="Old Name",
        phone_number="0912345678",
        password="securepass123",
    )
    user = register_user(db_session, registration_data)

    update_data = UserProfileUpdate(
        full_name="New Name",
        email="new@example.com",
    )

    updated_user = update_user_profile(db_session, user, update_data)

    assert updated_user.full_name == "New Name"
    assert updated_user.email == "new@example.com"


def test_update_user_can_clear_email(db_session):
    registration_data = UserRegister(
        full_name="Abdulaziz Abdurahman",
        phone_number="0912345678",
        email="old@example.com",
        password="securepass123",
    )
    user = register_user(db_session, registration_data)

    update_data = UserProfileUpdate(email=None)

    updated_user = update_user_profile(db_session, user, update_data)

    assert updated_user.email is None


def test_reject_duplicate_profile_email(db_session):
    first_user = register_user(
        db_session,
        UserRegister(
            full_name="First User",
            phone_number="0912345678",
            email="first@example.com",
            password="securepass123",
        ),
    )
    register_user(
        db_session,
        UserRegister(
            full_name="Second User",
            phone_number="0912345679",
            email="second@example.com",
            password="securepass123",
        ),
    )

    update_data = UserProfileUpdate(email="second@example.com")

    with pytest.raises(DuplicateEmailError):
        update_user_profile(db_session, first_user, update_data)

    assert first_user.email == "first@example.com"


def test_reject_empty_profile_update(db_session):
    user = register_user(
        db_session,
        UserRegister(
            full_name="Abdulaziz Abdurahman",
            phone_number="0912345678",
            password="securepass123",
        ),
    )

    update_data = UserProfileUpdate()

    with pytest.raises(EmptyProfileUpdateError):
        update_user_profile(db_session, user, update_data)


def test_refresh_access_tokens_rotates_refresh_token(db_session):
    user, tokens = _create_authenticated_session(db_session)

    old_hash = hash_refresh_token(tokens["refresh_token"])
    old_refresh_token = (
        db_session.query(RefreshToken).filter_by(token_hash=old_hash).one()
    )

    new_tokens = refresh_access_tokens(
        db_session,
        tokens["refresh_token"],
    )

    payload = decode_access_token(new_tokens["access_token"])
    new_hash = hash_refresh_token(new_tokens["refresh_token"])

    db_session.refresh(old_refresh_token)

    assert payload["sub"] == str(user.id)
    assert payload["sid"] == str(
        db_session.query(AuthSession).filter_by(user_id=user.id).one().id
    )
    assert new_tokens["refresh_token"] != tokens["refresh_token"]
    assert old_refresh_token.used_at is not None

    new_refresh_token = (
        db_session.query(RefreshToken).filter_by(token_hash=new_hash).one()
    )
    assert new_refresh_token.session_id == old_refresh_token.session_id
    assert new_refresh_token.used_at is None
    assert new_refresh_token.revoked_at is None


def test_refresh_access_tokens_rejects_unknown_token(db_session):
    with pytest.raises(InvalidRefreshTokenError) as exc:
        refresh_access_tokens(db_session, "unknown-refresh-token")

    assert str(exc.value) == "Invalid or expired refresh token."


def test_refresh_access_tokens_rejects_expired_token(db_session):
    _, tokens = _create_authenticated_session(db_session)

    refresh_token = db_session.query(RefreshToken).one()
    refresh_token.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()

    with pytest.raises(InvalidRefreshTokenError):
        refresh_access_tokens(db_session, tokens["refresh_token"])


def test_refresh_access_tokens_rejects_revoked_session(db_session):
    _, tokens = _create_authenticated_session(db_session)

    auth_session = db_session.query(AuthSession).one()
    auth_session.revoked_at = datetime.now(UTC)
    auth_session.revoke_reason = "test_revocation"
    db_session.commit()

    with pytest.raises(InvalidRefreshTokenError):
        refresh_access_tokens(db_session, tokens["refresh_token"])


def test_refresh_token_reuse_revokes_entire_session(db_session):
    _, tokens = _create_authenticated_session(db_session)

    refresh_access_tokens(
        db_session,
        tokens["refresh_token"],
    )

    auth_session = db_session.query(AuthSession).one()

    with pytest.raises(InvalidRefreshTokenError) as exc:
        refresh_access_tokens(db_session, tokens["refresh_token"])

    assert str(exc.value) == "Refresh token reuse detected."

    db_session.refresh(auth_session)
    assert auth_session.revoked_at is not None
    assert auth_session.revoke_reason == "refresh_token_reuse"

    db_session.expire_all()
    refresh_tokens = (
        db_session.query(RefreshToken).filter_by(session_id=auth_session.id).all()
    )

    assert len(refresh_tokens) == 2
    assert all(token.revoked_at is not None for token in refresh_tokens)


def _create_admin(db_session):
    admin = register_user(
        db_session,
        UserRegister(
            full_name="Test Admin",
            phone_number="0912345679",
            password="securepass123",
        ),
    )
    admin.is_admin = True
    db_session.commit()
    return admin


def test_suspend_account_records_audit_and_revokes_all_sessions(db_session):
    admin = _create_admin(db_session)
    target = register_user(
        db_session,
        UserRegister(
            full_name="Target User",
            phone_number="0912345680",
            password="securepass123",
        ),
    )

    first_tokens = login_user(
        db_session,
        UserLogin(
            phone_number=target.phone_number,
            password="securepass123",
        ),
    )
    second_tokens = login_user(
        db_session,
        UserLogin(
            phone_number=target.phone_number,
            password="securepass123",
        ),
    )

    updated = change_account_status(
        db_session,
        target_user_id=target.id,
        actor=admin,
        new_status="suspended",
        reason="Policy violation",
    )

    assert updated.status == "suspended"
    assert updated.is_active is False

    audits = (
        db_session.query(AccountStatusAudit).filter_by(target_user_id=target.id).all()
    )
    assert len(audits) == 1
    assert audits[0].actor_user_id == admin.id
    assert audits[0].previous_status == "active"
    assert audits[0].new_status == "suspended"
    assert audits[0].reason == "Policy violation"

    sessions = db_session.query(AuthSession).filter_by(user_id=target.id).all()
    assert len(sessions) == 2
    assert all(session.revoked_at is not None for session in sessions)
    assert all(session.revoke_reason == "account_suspended" for session in sessions)

    refresh_tokens = (
        db_session.query(RefreshToken)
        .join(AuthSession)
        .filter(AuthSession.user_id == target.id)
        .all()
    )
    assert len(refresh_tokens) == 2
    assert all(token.revoked_at is not None for token in refresh_tokens)

    with pytest.raises(InvalidRefreshTokenError):
        refresh_access_tokens(db_session, first_tokens["refresh_token"])

    with pytest.raises(InvalidRefreshTokenError):
        refresh_access_tokens(db_session, second_tokens["refresh_token"])


def test_reactivate_suspended_account_does_not_restore_sessions(db_session):
    admin = _create_admin(db_session)
    target, tokens = _create_authenticated_session(db_session)

    change_account_status(
        db_session,
        target_user_id=target.id,
        actor=admin,
        new_status="suspended",
        reason="Temporary review",
    )

    reactivated = change_account_status(
        db_session,
        target_user_id=target.id,
        actor=admin,
        new_status="active",
        reason="Review completed",
    )

    assert reactivated.status == "active"

    auth_session = db_session.query(AuthSession).one()
    assert auth_session.revoked_at is not None

    with pytest.raises(InvalidRefreshTokenError):
        refresh_access_tokens(db_session, tokens["refresh_token"])

    audits = (
        db_session.query(AccountStatusAudit)
        .filter_by(target_user_id=target.id)
        .order_by(AccountStatusAudit.created_at)
        .all()
    )
    assert len(audits) == 2
    assert [(a.previous_status, a.new_status) for a in audits] == [
        ("active", "suspended"),
        ("suspended", "active"),
    ]


def test_deleted_account_cannot_be_reactivated(db_session):
    admin = _create_admin(db_session)
    target = register_user(
        db_session,
        UserRegister(
            full_name="Deleted User",
            phone_number="0912345681",
            password="securepass123",
        ),
    )

    deleted = change_account_status(
        db_session,
        target_user_id=target.id,
        actor=admin,
        new_status="deleted",
        reason="User requested account deletion",
    )

    assert deleted.status == "deleted"

    with pytest.raises(InvalidAccountStatusTransitionError):
        change_account_status(
            db_session,
            target_user_id=target.id,
            actor=admin,
            new_status="active",
            reason="Attempted restoration",
        )

    assert (
        db_session.query(AccountStatusAudit).filter_by(target_user_id=target.id).count()
        == 1
    )


def test_reject_account_status_change_by_non_admin(db_session):
    actor = register_user(
        db_session,
        UserRegister(
            full_name="Regular User",
            phone_number="0912345682",
            password="securepass123",
        ),
    )
    target = register_user(
        db_session,
        UserRegister(
            full_name="Target User",
            phone_number="0912345683",
            password="securepass123",
        ),
    )

    with pytest.raises(AdminAuthorizationError):
        change_account_status(
            db_session,
            target_user_id=target.id,
            actor=actor,
            new_status="suspended",
            reason="Unauthorized attempt",
        )

    assert target.status == "active"
    assert db_session.query(AccountStatusAudit).count() == 0


def test_reject_account_status_change_for_missing_user(db_session):
    admin = _create_admin(db_session)

    with pytest.raises(AccountNotFoundError):
        change_account_status(
            db_session,
            target_user_id=uuid.uuid4(),
            actor=admin,
            new_status="suspended",
            reason="Missing account",
        )

    assert db_session.query(AccountStatusAudit).count() == 0


@pytest.mark.parametrize(
    ("new_status", "reason"),
    [
        ("unknown", "Invalid status"),
        ("suspended", ""),
        ("suspended", "   "),
        ("suspended", "x" * 501),
    ],
)
def test_reject_invalid_account_status_request(
    db_session,
    new_status,
    reason,
):
    admin = _create_admin(db_session)
    target = register_user(
        db_session,
        UserRegister(
            full_name="Target User",
            phone_number="0912345684",
            password="securepass123",
        ),
    )

    with pytest.raises(InvalidAccountStatusTransitionError):
        change_account_status(
            db_session,
            target_user_id=target.id,
            actor=admin,
            new_status=new_status,
            reason=reason,
        )

    assert target.status == "active"
    assert db_session.query(AccountStatusAudit).count() == 0


def test_account_status_change_rolls_back_if_audit_insert_fails(db_session):
    admin = _create_admin(db_session)
    target, _ = _create_authenticated_session(db_session)

    db_session.execute(
        text("""
            CREATE TRIGGER reject_account_audit_insert
            BEFORE INSERT ON account_status_audits
            BEGIN
                SELECT RAISE(ABORT, 'audit insert blocked');
            END;
        """)
    )
    db_session.commit()

    with pytest.raises(IntegrityError):
        change_account_status(
            db_session,
            target_user_id=target.id,
            actor=admin,
            new_status="suspended",
            reason="Test rollback",
        )

    db_session.expire_all()

    persisted_target = db_session.get(type(target), target.id)
    assert persisted_target.status == "active"

    auth_session = db_session.query(AuthSession).filter_by(user_id=target.id).one()
    assert auth_session.revoked_at is None
    assert auth_session.revoke_reason is None

    refresh_token = (
        db_session.query(RefreshToken).filter_by(session_id=auth_session.id).one()
    )
    assert refresh_token.revoked_at is None

    assert (
        db_session.query(AccountStatusAudit).filter_by(target_user_id=target.id).count()
        == 0
    )


def _create_second_admin(db_session):
    admin = register_user(
        db_session,
        UserRegister(
            full_name="Second Admin",
            phone_number="0912345690",
            password="securepass123",
        ),
    )
    admin.is_admin = True
    db_session.commit()
    return admin


def _assert_refused_without_side_effects(db_session, admin, new_status, message):
    login_user(
        db_session,
        UserLogin(phone_number="0912345679", password="securepass123"),
    )

    with pytest.raises(AccountProtectionError, match=message):
        change_account_status(
            db_session,
            target_user_id=admin.id,
            actor=admin,
            new_status=new_status,
            reason="Refused change",
        )

    db_session.expire_all()
    assert admin.status == "active"
    assert db_session.query(AccountStatusAudit).count() == 0
    session = db_session.query(AuthSession).filter_by(user_id=admin.id).one()
    assert session.revoked_at is None
    token = db_session.query(RefreshToken).filter_by(session_id=session.id).one()
    assert token.revoked_at is None


@pytest.mark.parametrize("new_status", ["suspended", "deleted"])
def test_admin_cannot_suspend_or_delete_self(db_session, new_status):
    admin = _create_admin(db_session)
    _create_second_admin(db_session)

    _assert_refused_without_side_effects(
        db_session, admin, new_status, "your own account"
    )


@pytest.mark.parametrize("new_status", ["suspended", "deleted"])
def test_last_active_admin_cannot_be_suspended_or_deleted(db_session, new_status):
    admin = _create_admin(db_session)
    other = _create_second_admin(db_session)
    change_account_status(
        db_session,
        target_user_id=other.id,
        actor=admin,
        new_status="suspended",
        reason="Leave one active administrator",
    )
    db_session.query(AccountStatusAudit).delete()
    db_session.commit()

    _assert_refused_without_side_effects(
        db_session, admin, new_status, "last active administrator"
    )


@pytest.mark.parametrize("new_status", ["suspended", "deleted"])
def test_admin_can_suspend_or_delete_another_admin(db_session, new_status):
    admin = _create_admin(db_session)
    other = _create_second_admin(db_session)

    updated = change_account_status(
        db_session,
        target_user_id=other.id,
        actor=admin,
        new_status=new_status,
        reason="Another active administrator remains",
    )

    assert updated.status == new_status
    assert db_session.query(AccountStatusAudit).count() == 1


def test_admin_can_reactivate_suspended_admin(db_session):
    admin = _create_admin(db_session)
    other = _create_second_admin(db_session)

    for new_status in ("suspended", "active"):
        updated = change_account_status(
            db_session,
            target_user_id=other.id,
            actor=admin,
            new_status=new_status,
            reason="Round trip",
        )

    assert updated.status == "active"
