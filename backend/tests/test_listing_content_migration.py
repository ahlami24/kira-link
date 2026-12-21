import importlib.util
import json
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import (
    JSON,
    CheckConstraint,
    Column,
    Integer,
    MetaData,
    Numeric,
    Table,
    Text,
    Uuid,
    create_engine,
    text,
)
from sqlalchemy.exc import IntegrityError

MIGRATION_PATH = (
    Path(__file__).parents[1]
    / "migrations"
    / "versions"
    / "e83d41a6b27c_generalize_listing_content.py"
)
SPEC = importlib.util.spec_from_file_location(
    "listing_content_migration",
    MIGRATION_PATH,
)
assert SPEC is not None
assert SPEC.loader is not None
MIGRATION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MIGRATION)


@pytest.fixture
def migration_connection():
    engine = create_engine("sqlite://")
    metadata = MetaData()
    listings = Table(
        "listings",
        metadata,
        Column("id", Uuid(), primary_key=True),
        Column("monthly_rent", Numeric(12, 2), nullable=False),
        Column("description", Text(), nullable=False),
        CheckConstraint(
            "monthly_rent > 0",
            name="ck_listings_monthly_rent_positive",
        ),
    )
    revisions = Table(
        "listing_revisions",
        metadata,
        Column("id", Uuid(), primary_key=True),
        Column(
            "snapshot_schema_version",
            Integer(),
            nullable=False,
            server_default=text("1"),
        ),
        Column("base_snapshot", JSON(), nullable=False),
        Column("proposed_snapshot", JSON(), nullable=False),
        CheckConstraint(
            "json_type(base_snapshot) = 'object'",
            name="ck_listing_revisions_base_snapshot_fields",
        ),
        CheckConstraint(
            "json_type(proposed_snapshot) = 'object'",
            name="ck_listing_revisions_proposed_snapshot_fields",
        ),
    )

    with engine.begin() as connection:
        metadata.create_all(connection)
        listing_id = uuid4()
        legacy_snapshot = {
            "property_type_id": str(uuid4()),
            "area_id": str(uuid4()),
            "monthly_rent": "15000.00",
            "size_sqm": None,
            "seating_capacity": None,
            "description": "Bright apartment near the market.",
            "location_detail": None,
        }
        connection.execute(
            listings.insert().values(
                id=listing_id,
                monthly_rent=15000,
                description=legacy_snapshot["description"],
            )
        )
        revision_id = uuid4()
        connection.execute(
            revisions.insert().values(
                id=revision_id,
                base_snapshot=legacy_snapshot,
                proposed_snapshot=legacy_snapshot,
            )
        )
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            MIGRATION.upgrade()

        yield connection, context, listing_id, revision_id, legacy_snapshot

    engine.dispose()


def test_migration_backfills_listing_content_and_preserves_history(
    migration_connection,
):
    connection, _, listing_id, revision_id, legacy_snapshot = migration_connection

    listing = (
        connection.execute(
            text(
                "SELECT title, description_locale, rent_amount, rent_period "
                "FROM listings WHERE id = :id"
            ),
            {"id": listing_id.hex},
        )
        .mappings()
        .one()
    )
    revision = (
        connection.execute(
            text(
                "SELECT base_snapshot, proposed_snapshot "
                "FROM listing_revisions WHERE id = :id"
            ),
            {"id": revision_id.hex},
        )
        .mappings()
        .one()
    )

    assert listing["title"] == "Bright apartment near the market."
    assert listing["description_locale"] == "om"
    assert listing["rent_amount"] == 15000
    assert listing["rent_period"] == "monthly"
    assert json.loads(revision["base_snapshot"]) == legacy_snapshot
    assert json.loads(revision["proposed_snapshot"]) == legacy_snapshot


def test_migration_sets_new_revision_default_and_accepts_new_snapshots(
    migration_connection,
):
    connection, _, _, _, _ = migration_connection
    snapshot = {
        "property_type_id": str(uuid4()),
        "area_id": str(uuid4()),
        "title": "New title",
        "description_locale": "en",
        "rent_amount": "1200.00",
        "rent_period": "weekly",
        "size_sqm": None,
        "seating_capacity": None,
        "description": "New description.",
        "location_detail": None,
    }

    revision_id = uuid4()
    connection.execute(
        text(
            "INSERT INTO listing_revisions "
            "(id, base_snapshot, proposed_snapshot) VALUES "
            "(:id, :snapshot, :snapshot)"
        ),
        {"id": revision_id.hex, "snapshot": json.dumps(snapshot)},
    )
    schema_version = connection.scalar(
        text("SELECT snapshot_schema_version FROM listing_revisions WHERE id = :id"),
        {"id": revision_id.hex},
    )

    assert schema_version == 2


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("title", ""),
        ("description_locale", "xx"),
        ("rent_period", "fortnightly"),
    ],
)
def test_migration_enforces_listing_content_constraints(
    migration_connection,
    column,
    value,
):
    connection, _, listing_id, _, _ = migration_connection

    with pytest.raises(IntegrityError):
        connection.execute(
            text(f"UPDATE listings SET {column} = :value WHERE id = :id"),
            {"value": value, "id": listing_id.hex},
        )


def test_migration_downgrade_restores_legacy_rent_column(migration_connection):
    connection, context, listing_id, revision_id, legacy_snapshot = migration_connection

    with Operations.context(context):
        MIGRATION.downgrade()

    columns = {
        row.name for row in connection.execute(text("PRAGMA table_info(listings)"))
    }
    assert "monthly_rent" in columns
    assert "rent_amount" not in columns
    rent = connection.scalar(
        text("SELECT monthly_rent FROM listings WHERE id = :id"),
        {"id": listing_id.hex},
    )
    revision = connection.execute(
        text(
            "SELECT snapshot_schema_version, base_snapshot, proposed_snapshot "
            "FROM listing_revisions WHERE id = :id"
        ),
        {"id": revision_id.hex},
    ).one()

    assert rent == 15000
    assert revision.snapshot_schema_version == 1
    assert json.loads(revision.base_snapshot) == legacy_snapshot
    assert json.loads(revision.proposed_snapshot) == legacy_snapshot


def test_migration_downgrade_refuses_non_monthly_rent(migration_connection):
    connection, context, listing_id, _, _ = migration_connection
    connection.execute(
        text("UPDATE listings SET rent_period = 'weekly' WHERE id = :id"),
        {"id": listing_id.hex},
    )

    with pytest.raises(RuntimeError, match="Cannot downgrade"):
        with Operations.context(context):
            MIGRATION.downgrade()


def test_migration_downgrade_refuses_custom_title(migration_connection):
    connection, context, listing_id, _, _ = migration_connection
    connection.execute(
        text("UPDATE listings SET title = 'Custom title' WHERE id = :id"),
        {"id": listing_id.hex},
    )

    with pytest.raises(RuntimeError, match="Cannot downgrade"):
        with Operations.context(context):
            MIGRATION.downgrade()
