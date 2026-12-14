import pytest
from fastapi import HTTPException

from app.core.dependencies import get_current_admin
from app.modules.users.models import User


def test_admin_user_is_allowed(db_session):
    admin = User(
        full_name="Admin User",
        phone_number="+251912345678",
        password_hash="test-hash",
        is_admin=True,
    )

    db_session.add(admin)
    db_session.commit()

    result = get_current_admin(admin)

    assert result is admin


def test_regular_user_is_forbidden(db_session):
    user = User(
        full_name="Regular User",
        phone_number="+251912345679",
        password_hash="test-hash",
        is_admin=False,
    )

    db_session.add(user)
    db_session.commit()

    with pytest.raises(HTTPException) as exc_info:
        get_current_admin(user)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "Administrator privileges required."
