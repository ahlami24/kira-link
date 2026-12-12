from sqlalchemy import inspect

from app.modules.users.models import User


def test_database_fixture_creates_users_table(db_session):
    inspector = inspect(db_session.get_bind())

    assert inspector.has_table(User.__tablename__)