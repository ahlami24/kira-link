import os
import uuid

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateSchema, DropSchema

import app.modules.catalogue.models  # noqa: F401
import app.modules.listings.models  # noqa: F401
import app.modules.locations.models  # noqa: F401
import app.modules.payments.models  # noqa: F401
import app.modules.promotions.models  # noqa: F401
from app.core.database import Base
from app.modules.listings.models import ListingPhotoConfig
from app.modules.users import models  # noqa: F401
from app.modules.users.models import (
    AccountStatusAudit,
    AuthSession,
    RefreshToken,
    User,
)


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)

    TestingSessionLocal = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    with TestingSessionLocal() as session:
        session.add(ListingPhotoConfig(id=1, max_photos=5))
        session.commit()
        yield session

    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        Base.metadata.drop_all(bind=connection)
    engine.dispose()


@pytest.fixture
def pg_tables():
    """Tables created by ``pg``. Override in a test module that needs others."""
    return [
        User.__table__,
        AccountStatusAudit.__table__,
        AuthSession.__table__,
        RefreshToken.__table__,
    ]


@pytest.fixture
def pg(pg_tables):
    """Yield ``(sessions, application_name)`` for a private PostgreSQL schema.

    Uses only TEST_POSTGRES_URL, which must point at a disposable database.
    Each session from ``sessions()`` can use its own connection. Migration
    triggers are not installed, and raw SQL is not redirected to the schema.
    """
    url = os.getenv("TEST_POSTGRES_URL")
    if not url:
        pytest.skip("TEST_POSTGRES_URL is not set")

    schema = f"test_pg_{uuid.uuid4().hex}"
    engine = create_engine(
        url,
        connect_args={"application_name": schema, "options": "-c lock_timeout=10s"},
    )
    try:
        scoped = engine.execution_options(schema_translate_map={None: schema})
        with engine.begin() as connection:
            connection.execute(CreateSchema(schema))
        try:
            Base.metadata.create_all(scoped, tables=pg_tables)
            yield (
                sessionmaker(bind=scoped, autoflush=False, expire_on_commit=False),
                schema,
            )
        finally:
            with engine.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))
    finally:
        engine.dispose()
