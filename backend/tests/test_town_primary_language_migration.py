import importlib.util
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Column, MetaData, String, Table, Uuid, create_engine, text
from sqlalchemy.exc import IntegrityError

MIGRATION_PATH = (
    Path(__file__).parents[1]
    / "migrations"
    / "versions"
    / "b7e5d2a91c40_add_town_primary_language.py"
)
SPEC = importlib.util.spec_from_file_location(
    "town_primary_language_migration",
    MIGRATION_PATH,
)
assert SPEC is not None
assert SPEC.loader is not None
MIGRATION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MIGRATION)


@pytest.fixture
def migrated_towns():
    engine = create_engine("sqlite://")
    metadata = MetaData()
    towns = Table(
        "towns",
        metadata,
        Column("id", Uuid(), primary_key=True),
        Column("slug", String(100), nullable=False),
    )

    with engine.begin() as connection:
        metadata.create_all(connection)
        existing_town_id = uuid4()
        connection.execute(
            towns.insert().values(id=existing_town_id, slug="shashamane")
        )
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            MIGRATION.upgrade()

        yield connection, existing_town_id, context

    engine.dispose()


def test_migration_backfills_existing_towns_and_enforces_supported_values(
    migrated_towns,
):
    connection, existing_town_id, _ = migrated_towns

    assert (
        connection.scalar(
            text("SELECT primary_language FROM towns WHERE id = :id"),
            {"id": existing_town_id.hex},
        )
        == "om"
    )

    new_town_id = uuid4()
    connection.execute(
        text(
            "INSERT INTO towns (id, slug, primary_language) VALUES (:id, 'adama', 'am')"
        ),
        {"id": new_town_id.hex},
    )

    with pytest.raises(IntegrityError):
        connection.execute(
            text(
                "INSERT INTO towns (id, slug, primary_language) "
                "VALUES (:id, 'invalid-town', 'fr')"
            ),
            {"id": uuid4().hex},
        )

    with pytest.raises(IntegrityError):
        connection.execute(
            text(
                "INSERT INTO towns (id, slug, primary_language) "
                "VALUES (:id, 'null-language', NULL)"
            ),
            {"id": uuid4().hex},
        )


def test_migration_downgrade_removes_primary_language_column(migrated_towns):
    connection, _, context = migrated_towns

    with Operations.context(context):
        MIGRATION.downgrade()

    column_names = connection.execute(text("PRAGMA table_info(towns)")).all()

    assert "primary_language" not in {row.name for row in column_names}
