import importlib.util
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import (
    Column,
    MetaData,
    Table,
    Uuid,
    create_engine,
    event,
    text,
)
from sqlalchemy.exc import IntegrityError

MIGRATION_PATH = (
    Path(__file__).parents[1]
    / "migrations"
    / "versions"
    / "8d42b67c1a90_add_contact_package_catalog.py"
)
SPEC = importlib.util.spec_from_file_location(
    "contact_package_catalog_migration",
    MIGRATION_PATH,
)
assert SPEC is not None
assert SPEC.loader is not None
MIGRATION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MIGRATION)


@pytest.fixture
def migration_connection():
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, _):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    metadata = MetaData()
    users = Table(
        "users",
        metadata,
        Column("id", Uuid(), primary_key=True),
    )

    with engine.begin() as connection:
        metadata.create_all(connection)
        admin_id = uuid4()
        connection.execute(users.insert().values(id=admin_id))
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            MIGRATION.upgrade()

        yield connection, admin_id, context

    engine.dispose()


def insert_package_and_plan(connection, admin_id, *, currency="ETB"):
    package_id = uuid4().hex
    plan_id = uuid4().hex
    connection.execute(
        text(
            "INSERT INTO contact_packages "
            "(id, code, display_name, display_order, created_by) "
            "VALUES (:id, 'starter', 'Starter', 1, :created_by)"
        ),
        {"id": package_id, "created_by": admin_id.hex},
    )
    connection.execute(
        text(
            "INSERT INTO contact_package_plans "
            "(id, package_id, version, amount, currency, contact_slots, "
            "access_duration_days, is_active, created_by) "
            "VALUES (:id, :package_id, 1, 99.00, :currency, 5, 30, 1, :created_by)"
        ),
        {
            "id": plan_id,
            "package_id": package_id,
            "currency": currency,
            "created_by": admin_id.hex,
        },
    )
    return package_id, plan_id


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("package_id", uuid4().hex),
        ("version", 2),
        ("amount", "100.00"),
        ("currency", "USD"),
        ("contact_slots", 10),
        ("access_duration_days", 60),
    ],
)
def test_sqlite_trigger_prevents_plan_term_updates(
    migration_connection,
    column,
    value,
):
    connection, admin_id, _ = migration_connection
    _, plan_id = insert_package_and_plan(connection, admin_id)

    with pytest.raises(IntegrityError):
        connection.execute(
            text(f"UPDATE contact_package_plans SET {column} = :value WHERE id = :id"),
            {"value": value, "id": plan_id},
        )


def test_migration_rejects_invalid_currency(migration_connection):
    connection, admin_id, _ = migration_connection

    with pytest.raises(IntegrityError):
        insert_package_and_plan(connection, admin_id, currency="1A2")


def test_sqlite_triggers_allow_activation_but_block_package_code_edits(
    migration_connection,
):
    connection, admin_id, _ = migration_connection
    package_id, plan_id = insert_package_and_plan(connection, admin_id)

    connection.execute(
        text("UPDATE contact_package_plans SET is_active = 0 WHERE id = :id"),
        {"id": plan_id},
    )
    assert (
        connection.scalar(
            text("SELECT is_active FROM contact_package_plans WHERE id = :id"),
            {"id": plan_id},
        )
        == 0
    )

    with pytest.raises(IntegrityError):
        connection.execute(
            text("UPDATE contact_packages SET code = 'renamed' WHERE id = :id"),
            {"id": package_id},
        )


def test_migration_downgrade_removes_triggers_and_tables(migration_connection):
    connection, _, context = migration_connection

    with Operations.context(context):
        MIGRATION.downgrade()

    remaining = (
        connection.execute(
            text(
                "SELECT name FROM sqlite_master "
                "WHERE name IN ('contact_packages', 'contact_package_plans', "
                "'trg_contact_package_plans_immutable_terms', "
                "'trg_contact_packages_immutable_code')"
            )
        )
        .scalars()
        .all()
    )

    assert remaining == []
