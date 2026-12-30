"""Test support: give an administrator's sessions completed MFA.

This writes the same column real verification writes. The authorization
dependencies are not replaced; the real enrollment flow is covered in
test_admin_authorization.py and test_mfa_enrollment.py.
"""

from datetime import UTC, datetime

from sqlalchemy import select

from app.modules.users.models import AuthSession


def verify_admin_sessions(db_session, admin, *, verified_at=None):
    """Mark the sessions this administrator has right now as MFA-verified."""
    sessions = db_session.scalars(
        select(AuthSession).where(
            AuthSession.user_id == admin.id,
            AuthSession.revoked_at.is_(None),
        )
    ).all()
    assert admin.is_admin and sessions

    for auth_session in sessions:
        auth_session.admin_mfa_verified_at = verified_at or datetime.now(UTC)
    db_session.commit()
