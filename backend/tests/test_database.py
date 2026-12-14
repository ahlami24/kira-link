from sqlalchemy import inspect

from app.modules.catalogue.models import (
    CategoryTranslation,
    PropertyCategory,
    PropertyType,
    PropertyTypeTranslation,
)
from app.modules.users.models import User


def test_database_fixture_creates_tables(db_session):
    inspector = inspect(db_session.get_bind())

    expected_tables = [
        User.__tablename__,
        PropertyCategory.__tablename__,
        CategoryTranslation.__tablename__,
        PropertyType.__tablename__,
        PropertyTypeTranslation.__tablename__,
    ]

    for table in expected_tables:
        assert inspector.has_table(table)
