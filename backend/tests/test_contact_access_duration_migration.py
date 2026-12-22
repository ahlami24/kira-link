import importlib.util
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    Uuid,
    create_engine,
    text,
)
from sqlalchemy.exc import IntegrityError


def load_migration(filename, module_name):
    migration_path = Path(__file__).parents[1] / "migrations" / "versions" / filename
    spec = importlib.util.spec_from_file_location(module_name, migration_path)
    assert spec is not None
    assert spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


PACKAGE_MIGRATION = load_migration(
    "8d42b67c1a90_add_contact_package_catalog.py",
    "contact_package_catalog_migration",
)
CONTACT_ACCESS_MIGRATION = load_migration(
    "c4c6a9c8b17f_add_contact_access_purchases.py",
    "contact_access_purchases_migration",
)
MIGRATION = load_migration(
    "9a7c3e1d5f20_configure_contact_access_duration.py",
    "contact_access_duration_migration",
)


@pytest.fixture
def migration_state():
    engine = create_engine("sqlite://")
    metadata = MetaData()
    users = Table(
        "users",
        metadata,
        Column("id", Uuid(), primary_key=True),
    )
    listings = Table(
        "listings",
        metadata,
        Column("id", Uuid(), primary_key=True),
    )
    listing_fee_plans = Table(
        "listing_fee_plans",
        metadata,
        Column("id", Uuid(), primary_key=True),
    )
    payment_orders = Table(
        "payment_orders",
        metadata,
        Column("id", Uuid(), primary_key=True),
        Column(
            "listing_id",
            Uuid(),
            ForeignKey("listings.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        Column(
            "user_id",
            Uuid(),
            ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        Column(
            "fee_plan_id",
            Uuid(),
            ForeignKey("listing_fee_plans.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        Column("plan_version", Integer(), nullable=False),
        Column("amount", Numeric(12, 2), nullable=False),
        Column("currency", String(3), nullable=False),
        Column("validity_days", Integer(), nullable=False),
        Column("status", String(30), nullable=False),
        Column("expires_at", DateTime(timezone=True), nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        CheckConstraint("amount > 0", name="ck_payment_orders_amount_positive"),
        CheckConstraint(
            "plan_version > 0", name="ck_payment_orders_plan_version_positive"
        ),
        CheckConstraint(
            "validity_days > 0", name="ck_payment_orders_validity_positive"
        ),
    )
    Table(
        "payment_attempts",
        metadata,
        Column("id", Uuid(), primary_key=True),
        Column(
            "payment_order_id",
            Uuid(),
            ForeignKey("payment_orders.id", ondelete="RESTRICT"),
            nullable=False,
        ),
    )

    with engine.begin() as connection:
        metadata.create_all(connection)
        admin_id = uuid4()
        listing_id = uuid4()
        listing_fee_plan_id = uuid4()
        order_id = uuid4()
        connection.execute(users.insert().values(id=admin_id))
        connection.execute(listings.insert().values(id=listing_id))
        connection.execute(listing_fee_plans.insert().values(id=listing_fee_plan_id))
        connection.execute(
            payment_orders.insert().values(
                id=order_id,
                listing_id=listing_id,
                user_id=admin_id,
                fee_plan_id=listing_fee_plan_id,
                plan_version=3,
                amount=100,
                currency="ETB",
                validity_days=30,
                status="paid",
                expires_at=datetime(2026, 12, 22),
                created_at=datetime(2026, 12, 21),
            )
        )
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            PACKAGE_MIGRATION.upgrade()
            CONTACT_ACCESS_MIGRATION.upgrade()

        contact_plan_id = uuid4()
        connection.execute(
            text(
                "INSERT INTO contact_access_fee_plans "
                "(id, version, amount, currency, is_active, created_by) "
                "VALUES (:id, 1, 79.00, 'ETB', 1, :created_by)"
            ),
            {"id": contact_plan_id.hex, "created_by": admin_id.hex},
        )

        yield (
            connection,
            context,
            admin_id,
            listing_id,
            order_id,
            contact_plan_id,
        )

    engine.dispose()


def apply_new_migration(context, direction):
    with Operations.context(context):
        getattr(MIGRATION, direction)()


def insert_contact_order(connection, admin_id, listing_id, plan_id, duration):
    connection.execute(
        text(
            "INSERT INTO payment_orders "
            "(id, listing_id, user_id, purchase_type, fee_plan_id, "
            "contact_access_fee_plan_id, plan_version, amount, currency, "
            "validity_days, access_duration_days, status, expires_at, created_at) "
            "VALUES (:id, :listing_id, :user_id, 'listing_contact_access', "
            "NULL, :plan_id, 1, 79, 'ETB', NULL, :duration, 'awaiting_payment', "
            "'2026-12-23 00:00:00', '2026-12-22 00:00:00')"
        ),
        {
            "id": uuid4().hex,
            "listing_id": listing_id.hex,
            "user_id": admin_id.hex,
            "plan_id": plan_id.hex,
            "duration": duration,
        },
    )


def test_upgrade_backfills_plan_duration_and_accepts_configured_order_duration(
    migration_state,
):
    connection, context, admin_id, listing_id, _, plan_id = migration_state

    apply_new_migration(context, "upgrade")

    assert (
        connection.scalar(
            text(
                "SELECT access_duration_days FROM contact_access_fee_plans "
                "WHERE id = :id"
            ),
            {"id": plan_id.hex},
        )
        == 5
    )
    insert_contact_order(connection, admin_id, listing_id, plan_id, 13)

    for invalid_duration in (0, None):
        with pytest.raises(IntegrityError):
            insert_contact_order(
                connection,
                admin_id,
                listing_id,
                plan_id,
                invalid_duration,
            )

    with pytest.raises(IntegrityError):
        connection.execute(
            text(
                "INSERT INTO contact_access_fee_plans "
                "(id, version, amount, currency, access_duration_days, "
                "is_active, created_by) "
                "VALUES (:id, 2, 79.00, 'ETB', 0, 1, :created_by)"
            ),
            {"id": uuid4().hex, "created_by": admin_id.hex},
        )

    order_constraint = connection.scalar(
        text(
            "SELECT sql FROM sqlite_master WHERE type = 'table' "
            "AND name = 'payment_orders'"
        )
    )
    assert "access_duration_days = 5" not in order_constraint


def test_upgrade_drops_empty_package_tables_indexes_and_triggers(migration_state):
    connection, context, *_ = migration_state

    apply_new_migration(context, "upgrade")

    remaining = (
        connection.execute(
            text(
                "SELECT name FROM sqlite_master WHERE name IN ("
                "'contact_packages', 'contact_package_plans', "
                "'uq_contact_package_plans_active_package', "
                "'trg_contact_package_plans_immutable_terms', "
                "'trg_contact_packages_immutable_code')"
            )
        )
        .scalars()
        .all()
    )
    assert remaining == []


def test_upgrade_refuses_to_drop_package_data(migration_state):
    connection, context, admin_id, *_ = migration_state
    connection.execute(
        text(
            "INSERT INTO contact_packages "
            "(id, code, display_name, display_order, created_by) "
            "VALUES (:id, 'starter', 'Starter', 1, :created_by)"
        ),
        {"id": uuid4().hex, "created_by": admin_id.hex},
    )

    with pytest.raises(RuntimeError, match="contact package tables while they contain"):
        apply_new_migration(context, "upgrade")

    assert connection.scalar(text("SELECT count(*) FROM contact_packages")) == 1
    columns = {
        row.name
        for row in connection.execute(
            text("PRAGMA table_info(contact_access_fee_plans)")
        )
    }
    assert "access_duration_days" not in columns


def test_downgrade_restores_package_schema_and_previous_order_constraint(
    migration_state,
):
    connection, context, *_ = migration_state

    apply_new_migration(context, "upgrade")
    apply_new_migration(context, "downgrade")

    columns = {
        row.name
        for row in connection.execute(
            text("PRAGMA table_info(contact_access_fee_plans)")
        )
    }
    assert "access_duration_days" not in columns
    order_constraint = connection.scalar(
        text(
            "SELECT sql FROM sqlite_master WHERE type = 'table' "
            "AND name = 'payment_orders'"
        )
    )
    assert "access_duration_days = 5" in order_constraint
    assert (
        connection.scalar(
            text(
                "SELECT count(*) FROM sqlite_master WHERE type = 'table' "
                "AND name IN ('contact_packages', 'contact_package_plans')"
            )
        )
        == 2
    )
    assert (
        connection.scalar(
            text(
                "SELECT count(*) FROM sqlite_master WHERE type = 'trigger' "
                "AND name IN ('trg_contact_package_plans_immutable_terms', "
                "'trg_contact_packages_immutable_code')"
            )
        )
        == 2
    )


def test_downgrade_refuses_to_discard_custom_plan_duration(migration_state):
    connection, context, admin_id, *_ = migration_state

    apply_new_migration(context, "upgrade")
    connection.execute(
        text(
            "INSERT INTO contact_access_fee_plans "
            "(id, version, amount, currency, access_duration_days, "
            "is_active, created_by) "
            "VALUES (:id, 2, 99.00, 'ETB', 12, 0, :created_by)"
        ),
        {"id": uuid4().hex, "created_by": admin_id.hex},
    )

    with pytest.raises(RuntimeError, match="cannot represent those terms"):
        apply_new_migration(context, "downgrade")


def test_upgrade_makes_contact_access_plan_duration_immutable(migration_state):
    connection, context, _, _, _, plan_id = migration_state

    apply_new_migration(context, "upgrade")

    with pytest.raises(
        IntegrityError, match="contact access fee plan terms are immutable"
    ):
        connection.execute(
            text(
                "UPDATE contact_access_fee_plans "
                "SET access_duration_days = 12 WHERE id = :id"
            ),
            {"id": plan_id.hex},
        )


def test_downgrade_refuses_to_discard_custom_order_duration(migration_state):
    connection, context, admin_id, listing_id, _, plan_id = migration_state

    apply_new_migration(context, "upgrade")
    insert_contact_order(connection, admin_id, listing_id, plan_id, 12)

    with pytest.raises(RuntimeError, match="cannot represent those terms"):
        apply_new_migration(context, "downgrade")
