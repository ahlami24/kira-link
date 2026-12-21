import importlib.util
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import (
    Boolean,
    Column,
    ForeignKey,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    UniqueConstraint,
    Uuid,
    create_engine,
    text,
)
from sqlalchemy.exc import IntegrityError

MIGRATION_PATH = (
    Path(__file__).parents[1]
    / "migrations"
    / "versions"
    / "91c2d7e4a6b8_add_town_specific_listing_fee_plans.py"
)
SPEC = importlib.util.spec_from_file_location(
    "town_listing_fee_plan_migration",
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
    users = Table(
        "users",
        metadata,
        Column("id", Uuid(), primary_key=True),
    )
    property_types = Table(
        "property_types",
        metadata,
        Column("id", Uuid(), primary_key=True),
    )
    Table(
        "towns",
        metadata,
        Column("id", Uuid(), primary_key=True),
    )
    fee_plans = Table(
        "listing_fee_plans",
        metadata,
        Column("id", Uuid(), primary_key=True),
        Column(
            "property_type_id",
            Uuid(),
            ForeignKey("property_types.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        Column("version", Integer(), nullable=False),
        Column("amount", Numeric(12, 2), nullable=False),
        Column("currency", String(3), nullable=False),
        Column("validity_days", Integer(), nullable=False),
        Column("is_active", Boolean(), nullable=False),
        Column(
            "created_by",
            Uuid(),
            ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        UniqueConstraint(
            "property_type_id",
            "version",
            name="uq_listing_fee_plans_type_version",
        ),
    )
    payment_orders = Table(
        "payment_orders",
        metadata,
        Column("id", Uuid(), primary_key=True),
        Column(
            "fee_plan_id",
            Uuid(),
            ForeignKey("listing_fee_plans.id", ondelete="RESTRICT"),
            nullable=False,
        ),
    )

    with engine.begin() as connection:
        metadata.create_all(connection)
        connection.execute(
            text(
                "CREATE UNIQUE INDEX uq_listing_fee_plans_active_type "
                "ON listing_fee_plans (property_type_id) WHERE is_active = 1"
            )
        )
        user_id, property_type_id = uuid4(), uuid4()
        fee_plan_id, order_id = uuid4(), uuid4()
        connection.execute(users.insert().values(id=user_id))
        connection.execute(property_types.insert().values(id=property_type_id))
        connection.execute(
            fee_plans.insert().values(
                id=fee_plan_id,
                property_type_id=property_type_id,
                version=1,
                amount=100,
                currency="ETB",
                validity_days=30,
                is_active=True,
                created_by=user_id,
            )
        )
        connection.execute(
            payment_orders.insert().values(
                id=order_id,
                fee_plan_id=fee_plan_id,
            )
        )
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            MIGRATION.upgrade()

        yield connection, context, user_id, property_type_id, fee_plan_id, order_id

    engine.dispose()


def insert_plan(
    connection,
    *,
    plan_id,
    property_type_id,
    user_id,
    version,
    town_id=None,
    is_active=False,
):
    connection.execute(
        text(
            "INSERT INTO listing_fee_plans "
            "(id, property_type_id, town_id, version, amount, currency, "
            "validity_days, is_active, created_by) "
            "VALUES (:id, :property_type_id, :town_id, :version, 100, 'ETB', "
            "30, :is_active, :created_by)"
        ),
        {
            "id": plan_id.hex,
            "property_type_id": property_type_id.hex,
            "town_id": town_id.hex if town_id else None,
            "version": version,
            "is_active": is_active,
            "created_by": user_id.hex,
        },
    )


def test_migration_preserves_global_rows_and_applies_scope_indexes(
    migration_connection,
):
    connection, _, user_id, property_type_id, original_plan_id, order_id = (
        migration_connection
    )
    shashamane_id, adama_id = uuid4(), uuid4()
    connection.execute(
        text("INSERT INTO towns (id) VALUES (:id), (:other_id)"),
        {"id": shashamane_id.hex, "other_id": adama_id.hex},
    )

    assert (
        connection.scalar(
            text("SELECT town_id FROM listing_fee_plans WHERE id = :id"),
            {"id": original_plan_id.hex},
        )
        is None
    )
    assert (
        connection.scalar(
            text("SELECT fee_plan_id FROM payment_orders WHERE id = :id"),
            {"id": order_id.hex},
        )
        == original_plan_id.hex
    )
    town_foreign_key = next(
        row
        for row in connection.execute(
            text("PRAGMA foreign_key_list(listing_fee_plans)")
        ).mappings()
        if row["from"] == "town_id"
    )
    assert town_foreign_key["on_delete"] == "RESTRICT"

    insert_plan(
        connection,
        plan_id=uuid4(),
        property_type_id=property_type_id,
        user_id=user_id,
        version=1,
        town_id=shashamane_id,
        is_active=True,
    )
    insert_plan(
        connection,
        plan_id=uuid4(),
        property_type_id=property_type_id,
        user_id=user_id,
        version=1,
        town_id=adama_id,
        is_active=True,
    )
    insert_plan(
        connection,
        plan_id=uuid4(),
        property_type_id=property_type_id,
        user_id=user_id,
        version=2,
        is_active=False,
    )

    with pytest.raises(IntegrityError):
        insert_plan(
            connection,
            plan_id=uuid4(),
            property_type_id=property_type_id,
            user_id=user_id,
            version=1,
            town_id=shashamane_id,
        )

    with pytest.raises(RuntimeError, match="town-specific"):
        with Operations.context(migration_connection[1]):
            MIGRATION.downgrade()


def test_migration_downgrade_restores_global_constraints(migration_connection):
    connection, context, _, property_type_id, original_plan_id, order_id = (
        migration_connection
    )

    with Operations.context(context):
        MIGRATION.downgrade()

    column_names = {
        row.name
        for row in connection.execute(text("PRAGMA table_info(listing_fee_plans)"))
    }
    assert "town_id" not in column_names
    assert (
        connection.scalar(
            text("SELECT id FROM listing_fee_plans WHERE id = :id"),
            {"id": original_plan_id.hex},
        )
        == original_plan_id.hex
    )
    assert (
        connection.scalar(
            text("SELECT fee_plan_id FROM payment_orders WHERE id = :id"),
            {"id": order_id.hex},
        )
        == original_plan_id.hex
    )

    duplicate_id = uuid4()
    with pytest.raises(IntegrityError):
        connection.execute(
            text(
                "INSERT INTO listing_fee_plans "
                "(id, property_type_id, version, amount, currency, "
                "validity_days, is_active, created_by) "
                "VALUES (:id, :property_type_id, 1, 100, 'ETB', 30, 0, "
                "(SELECT created_by FROM listing_fee_plans LIMIT 1))"
            ),
            {
                "id": duplicate_id.hex,
                "property_type_id": property_type_id.hex,
            },
        )

    with pytest.raises(IntegrityError):
        connection.execute(
            text(
                "INSERT INTO listing_fee_plans "
                "(id, property_type_id, version, amount, currency, "
                "validity_days, is_active, created_by) "
                "VALUES (:id, :property_type_id, 2, 100, 'ETB', 30, 1, "
                "(SELECT created_by FROM listing_fee_plans LIMIT 1))"
            ),
            {
                "id": uuid4().hex,
                "property_type_id": property_type_id.hex,
            },
        )
