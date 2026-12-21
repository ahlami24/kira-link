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

MIGRATION_PATH = (
    Path(__file__).parents[1]
    / "migrations"
    / "versions"
    / "c4c6a9c8b17f_add_contact_access_purchases.py"
)
SPEC = importlib.util.spec_from_file_location(
    "contact_access_purchases_migration",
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
        fee_plan_id = uuid4()
        order_id = uuid4()
        connection.execute(users.insert().values(id=admin_id))
        connection.execute(listings.insert().values(id=listing_id))
        connection.execute(listing_fee_plans.insert().values(id=fee_plan_id))
        connection.execute(
            payment_orders.insert().values(
                id=order_id,
                listing_id=listing_id,
                user_id=admin_id,
                fee_plan_id=fee_plan_id,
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
            MIGRATION.upgrade()

        yield connection, context, admin_id, listing_id, fee_plan_id, order_id

    engine.dispose()


def insert_contact_plan(connection, admin_id, *, plan_id=None):
    plan_id = plan_id or uuid4()
    connection.execute(
        text(
            "INSERT INTO contact_access_fee_plans "
            "(id, version, amount, currency, is_active, created_by) "
            "VALUES (:id, 1, 79.00, 'ETB', 1, :created_by)"
        ),
        {"id": plan_id.hex, "created_by": admin_id.hex},
    )
    return plan_id


def test_migration_backfills_existing_orders_as_listing_publication(
    migration_connection,
):
    connection, _, _, _, fee_plan_id, order_id = migration_connection
    order = (
        connection.execute(
            text(
                "SELECT purchase_type, fee_plan_id, contact_access_fee_plan_id, "
                "plan_version, amount, currency, validity_days, access_duration_days "
                "FROM payment_orders WHERE id = :id"
            ),
            {"id": order_id.hex},
        )
        .mappings()
        .one()
    )

    assert order["purchase_type"] == "listing_publication"
    assert order["fee_plan_id"] == fee_plan_id.hex
    assert order["contact_access_fee_plan_id"] is None
    assert order["plan_version"] == 3
    assert order["amount"] == 100
    assert order["currency"] == "ETB"
    assert order["validity_days"] == 30
    assert order["access_duration_days"] is None


def test_migration_enforces_purchase_references_plan_uniqueness_and_immutability(
    migration_connection,
):
    connection, _, admin_id, listing_id, _, _ = migration_connection
    plan_id = insert_contact_plan(connection, admin_id)

    with pytest.raises(IntegrityError):
        insert_contact_plan(connection, admin_id, plan_id=uuid4())

    with pytest.raises(IntegrityError):
        connection.execute(
            text("UPDATE contact_access_fee_plans SET amount = 80 WHERE id = :id"),
            {"id": plan_id.hex},
        )

    contact_order_id = uuid4()
    connection.execute(
        text(
            "INSERT INTO payment_orders "
            "(id, listing_id, user_id, purchase_type, fee_plan_id, "
            "contact_access_fee_plan_id, plan_version, amount, currency, "
            "validity_days, access_duration_days, status, expires_at, created_at) "
            "VALUES (:id, :listing_id, :user_id, 'listing_contact_access', "
            "NULL, :plan_id, 1, 79, 'ETB', NULL, 5, 'awaiting_payment', "
            "'2026-12-23 00:00:00', '2026-12-22 00:00:00')"
        ),
        {
            "id": contact_order_id.hex,
            "listing_id": listing_id.hex,
            "user_id": admin_id.hex,
            "plan_id": plan_id.hex,
        },
    )

    with pytest.raises(IntegrityError):
        connection.execute(
            text(
                "INSERT INTO payment_orders "
                "(id, listing_id, user_id, purchase_type, fee_plan_id, "
                "contact_access_fee_plan_id, plan_version, amount, currency, "
                "validity_days, access_duration_days, status, expires_at, created_at) "
                "VALUES (:id, :listing_id, :user_id, 'listing_contact_access', "
                "NULL, NULL, 1, 79, 'ETB', NULL, 5, 'awaiting_payment', "
                "'2026-12-23 00:00:00', '2026-12-22 00:00:00')"
            ),
            {
                "id": uuid4().hex,
                "listing_id": listing_id.hex,
                "user_id": admin_id.hex,
            },
        )

    entitlement_id = uuid4()
    connection.execute(
        text(
            "INSERT INTO contact_access "
            "(id, user_id, listing_id, payment_order_id, granted_at, expires_at) "
            "VALUES (:id, :user_id, :listing_id, :order_id, "
            "'2026-12-22 00:00:00', '2026-12-27 00:00:00')"
        ),
        {
            "id": entitlement_id.hex,
            "user_id": admin_id.hex,
            "listing_id": listing_id.hex,
            "order_id": contact_order_id.hex,
        },
    )
    with pytest.raises(IntegrityError):
        connection.execute(
            text(
                "INSERT INTO contact_access "
                "(id, user_id, listing_id, payment_order_id, granted_at, expires_at) "
                "VALUES (:id, :user_id, :listing_id, :order_id, "
                "'2026-12-22 00:00:00', '2026-12-27 00:00:00')"
            ),
            {
                "id": uuid4().hex,
                "user_id": admin_id.hex,
                "listing_id": listing_id.hex,
                "order_id": contact_order_id.hex,
            },
        )


def test_migration_downgrade_restores_legacy_order_shape(migration_connection):
    connection, context, _, _, fee_plan_id, order_id = migration_connection

    with Operations.context(context):
        MIGRATION.downgrade()

    columns = {
        row.name
        for row in connection.execute(text("PRAGMA table_info(payment_orders)"))
    }
    assert "purchase_type" not in columns
    assert "contact_access_fee_plan_id" not in columns
    assert "access_duration_days" not in columns
    row = connection.execute(
        text(
            "SELECT fee_plan_id, validity_days, amount "
            "FROM payment_orders WHERE id = :id"
        ),
        {"id": order_id.hex},
    ).one()
    assert row.fee_plan_id == fee_plan_id.hex
    assert row.validity_days == 30
    assert row.amount == 100
