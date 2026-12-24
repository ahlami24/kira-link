import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.modules.catalogue.models  # noqa: F401
import app.modules.listings.models  # noqa: F401
import app.modules.locations.models  # noqa: F401
import app.modules.payments.models  # noqa: F401
import app.modules.promotions.models  # noqa: F401
from app.core.database import Base
from app.modules.listings.models import ListingPhotoConfig
from app.modules.users import models  # noqa: F401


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
