from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

import app.modules.catalogue.models  # noqa: F401
import app.modules.listings.models  # noqa: F401
import app.modules.locations.models  # noqa: F401
import app.modules.payments.models  # noqa: F401
import app.modules.promotions.models  # noqa: F401
from app.core.config import settings
from app.core.database import Base
from app.modules.users.models import AuthSession, RefreshToken, User  # noqa: F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations without creating a database connection."""
    context.configure(
        url=settings.DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations using a live database connection."""
    connectable = create_engine(
        settings.DATABASE_URL,
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )

        with context.begin_transaction():
            context.run_migrations()

    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
