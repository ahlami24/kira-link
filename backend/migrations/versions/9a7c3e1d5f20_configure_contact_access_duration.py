"""Configure per-listing contact-access duration and remove package catalog.

Revision ID: 9a7c3e1d5f20
Revises: e83d41a6b27c
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9a7c3e1d5f20"
down_revision: str | Sequence[str] | None = "e83d41a6b27c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_PLAN_IMMUTABILITY_FUNCTION = "prevent_contact_access_fee_plan_terms_update"
_PACKAGE_PLAN_IMMUTABILITY_FUNCTION = "prevent_contact_package_plan_terms_update"
_PACKAGE_CODE_IMMUTABILITY_FUNCTION = "prevent_contact_package_code_update"


def _create_contact_plan_trigger(*, include_duration: bool) -> None:
    dialect_name = op.get_bind().dialect.name
    if include_duration:
        update_fields = "version, amount, currency, access_duration_days"
        duration_condition = (
            " OR NEW.access_duration_days IS NOT OLD.access_duration_days"
        )
        duration_distinct = (
            " OR NEW.access_duration_days IS DISTINCT FROM OLD.access_duration_days"
        )
    else:
        update_fields = "version, amount, currency"
        duration_condition = ""
        duration_distinct = ""

    if dialect_name == "sqlite":
        op.execute(
            "DROP TRIGGER IF EXISTS trg_contact_access_fee_plans_immutable_terms"
        )
        op.execute(
            f"""
            CREATE TRIGGER trg_contact_access_fee_plans_immutable_terms
            BEFORE UPDATE OF {update_fields}
            ON contact_access_fee_plans
            FOR EACH ROW
            WHEN NEW.version IS NOT OLD.version
              OR NEW.amount IS NOT OLD.amount
              OR NEW.currency IS NOT OLD.currency
              {duration_condition}
            BEGIN
                SELECT RAISE(ABORT, 'contact access fee plan terms are immutable');
            END;
            """
        )
    else:
        op.execute(
            f"""
            CREATE OR REPLACE FUNCTION {_PLAN_IMMUTABILITY_FUNCTION}()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF NEW.version IS DISTINCT FROM OLD.version
                   OR NEW.amount IS DISTINCT FROM OLD.amount
                   OR NEW.currency IS DISTINCT FROM OLD.currency
                   {duration_distinct}
                THEN
                    RAISE EXCEPTION 'contact access fee plan terms are immutable'
                        USING ERRCODE = 'check_violation';
                END IF;
                RETURN NEW;
            END;
            $$;
            """
        )


def _drop_package_triggers() -> None:
    dialect_name = op.get_bind().dialect.name
    if dialect_name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_contact_package_plans_immutable_terms")
        op.execute("DROP TRIGGER IF EXISTS trg_contact_packages_immutable_code")
    else:
        op.execute(
            "DROP TRIGGER IF EXISTS trg_contact_package_plans_immutable_terms "
            "ON contact_package_plans"
        )
        op.execute(
            "DROP TRIGGER IF EXISTS trg_contact_packages_immutable_code "
            "ON contact_packages"
        )
        op.execute(f"DROP FUNCTION IF EXISTS {_PACKAGE_PLAN_IMMUTABILITY_FUNCTION}()")
        op.execute(f"DROP FUNCTION IF EXISTS {_PACKAGE_CODE_IMMUTABILITY_FUNCTION}()")


def _create_package_tables() -> None:
    dialect_name = op.get_bind().dialect.name
    currency_constraint = (
        sa.CheckConstraint(
            "currency GLOB '[A-Z][A-Z][A-Z]'",
            name="ck_contact_package_plans_currency_valid",
        )
        if dialect_name == "sqlite"
        else sa.CheckConstraint(
            "currency ~ '^[A-Z]{3}$'",
            name="ck_contact_package_plans_currency_valid",
        )
    )

    op.create_table(
        "contact_packages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=50), nullable=False),
        sa.Column("display_name", sa.String(length=100), nullable=False),
        sa.Column(
            "display_order",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(code) > 0 AND code = lower(code)",
            name="ck_contact_packages_code_normalized",
        ),
        sa.CheckConstraint(
            "length(trim(display_name)) > 0",
            name="ck_contact_packages_display_name_nonempty",
        ),
        sa.CheckConstraint(
            "display_order >= 0",
            name="ck_contact_packages_display_order_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_contact_packages_code"),
    )
    op.create_table(
        "contact_package_plans",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("package_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column(
            "currency",
            sa.String(length=3),
            server_default=sa.text("'ETB'"),
            nullable=False,
        ),
        sa.Column("contact_slots", sa.Integer(), nullable=False),
        sa.Column("access_duration_days", sa.Integer(), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "version > 0",
            name="ck_contact_package_plans_version_positive",
        ),
        sa.CheckConstraint(
            "amount > 0",
            name="ck_contact_package_plans_amount_positive",
        ),
        currency_constraint,
        sa.CheckConstraint(
            "contact_slots > 0",
            name="ck_contact_package_plans_slots_positive",
        ),
        sa.CheckConstraint(
            "access_duration_days > 0",
            name="ck_contact_package_plans_duration_positive",
        ),
        sa.ForeignKeyConstraint(
            ["package_id"],
            ["contact_packages.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "package_id",
            "version",
            name="uq_contact_package_plans_package_version",
        ),
    )
    op.create_index(
        "uq_contact_package_plans_active_package",
        "contact_package_plans",
        ["package_id"],
        unique=True,
        postgresql_where=sa.text("is_active = true"),
        sqlite_where=sa.text("is_active = true"),
    )


def _create_package_triggers() -> None:
    dialect_name = op.get_bind().dialect.name
    if dialect_name == "sqlite":
        op.execute(
            """
            CREATE TRIGGER trg_contact_package_plans_immutable_terms
            BEFORE UPDATE OF
                package_id,
                version,
                amount,
                currency,
                contact_slots,
                access_duration_days
            ON contact_package_plans
            FOR EACH ROW
            WHEN NEW.package_id IS NOT OLD.package_id
              OR NEW.version IS NOT OLD.version
              OR NEW.amount IS NOT OLD.amount
              OR NEW.currency IS NOT OLD.currency
              OR NEW.contact_slots IS NOT OLD.contact_slots
              OR NEW.access_duration_days IS NOT OLD.access_duration_days
            BEGIN
                SELECT RAISE(ABORT, 'contact package plan terms are immutable');
            END;
            """
        )
        op.execute(
            """
            CREATE TRIGGER trg_contact_packages_immutable_code
            BEFORE UPDATE OF code ON contact_packages
            FOR EACH ROW
            WHEN NEW.code IS NOT OLD.code
            BEGIN
                SELECT RAISE(ABORT, 'contact package code is immutable');
            END;
            """
        )
    else:
        op.execute(
            f"""
            CREATE FUNCTION {_PACKAGE_PLAN_IMMUTABILITY_FUNCTION}()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF NEW.package_id IS DISTINCT FROM OLD.package_id
                   OR NEW.version IS DISTINCT FROM OLD.version
                   OR NEW.amount IS DISTINCT FROM OLD.amount
                   OR NEW.currency IS DISTINCT FROM OLD.currency
                   OR NEW.contact_slots IS DISTINCT FROM OLD.contact_slots
                   OR NEW.access_duration_days IS DISTINCT FROM OLD.access_duration_days
                THEN
                    RAISE EXCEPTION 'contact package plan terms are immutable'
                        USING ERRCODE = 'check_violation';
                END IF;
                RETURN NEW;
            END;
            $$;
            """
        )
        op.execute(
            f"""
            CREATE TRIGGER trg_contact_package_plans_immutable_terms
            BEFORE UPDATE ON contact_package_plans
            FOR EACH ROW
            EXECUTE FUNCTION {_PACKAGE_PLAN_IMMUTABILITY_FUNCTION}();
            """
        )
        op.execute(
            f"""
            CREATE FUNCTION {_PACKAGE_CODE_IMMUTABILITY_FUNCTION}()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF NEW.code IS DISTINCT FROM OLD.code THEN
                    RAISE EXCEPTION 'contact package code is immutable'
                        USING ERRCODE = 'check_violation';
                END IF;
                RETURN NEW;
            END;
            $$;
            """
        )
        op.execute(
            f"""
            CREATE TRIGGER trg_contact_packages_immutable_code
            BEFORE UPDATE ON contact_packages
            FOR EACH ROW
            EXECUTE FUNCTION {_PACKAGE_CODE_IMMUTABILITY_FUNCTION}();
            """
        )


def upgrade() -> None:
    dialect_name = op.get_bind().dialect.name
    if dialect_name not in {"sqlite", "postgresql"}:
        raise RuntimeError(
            f"Contact-access duration migration is not supported on {dialect_name}."
        )

    bind = op.get_bind()
    package_count = bind.scalar(sa.text("SELECT count(*) FROM contact_packages"))
    package_plan_count = bind.scalar(
        sa.text("SELECT count(*) FROM contact_package_plans")
    )
    if package_count or package_plan_count:
        raise RuntimeError(
            "Cannot remove obsolete contact package tables while they contain data "
            f"(contact_packages: {package_count}, "
            f"contact_package_plans: {package_plan_count})."
        )

    _drop_package_triggers()
    op.drop_index(
        "uq_contact_package_plans_active_package",
        table_name="contact_package_plans",
        postgresql_where=sa.text("is_active = true"),
        sqlite_where=sa.text("is_active = true"),
    )
    op.drop_table("contact_package_plans")
    op.drop_table("contact_packages")

    if dialect_name == "sqlite":
        op.execute(
            "DROP TRIGGER IF EXISTS trg_contact_access_fee_plans_immutable_terms"
        )

    op.add_column(
        "contact_access_fee_plans",
        sa.Column("access_duration_days", sa.Integer(), nullable=True),
    )
    op.execute("UPDATE contact_access_fee_plans SET access_duration_days = 5")
    with op.batch_alter_table("contact_access_fee_plans") as batch_op:
        batch_op.alter_column(
            "access_duration_days",
            existing_type=sa.Integer(),
            nullable=False,
            server_default=sa.text("5"),
        )
        batch_op.create_check_constraint(
            "ck_contact_access_fee_plans_duration_positive",
            "access_duration_days > 0",
        )
    _create_contact_plan_trigger(include_duration=True)

    with op.batch_alter_table("payment_orders") as batch_op:
        batch_op.drop_constraint(
            "ck_payment_orders_purchase_references_valid",
            type_="check",
        )
        batch_op.create_check_constraint(
            "ck_payment_orders_purchase_references_valid",
            "("
            "purchase_type = 'listing_publication' "
            "AND fee_plan_id IS NOT NULL "
            "AND contact_access_fee_plan_id IS NULL "
            "AND validity_days IS NOT NULL "
            "AND validity_days > 0 "
            "AND access_duration_days IS NULL"
            ") OR ("
            "purchase_type = 'listing_contact_access' "
            "AND fee_plan_id IS NULL "
            "AND contact_access_fee_plan_id IS NOT NULL "
            "AND validity_days IS NULL "
            "AND access_duration_days IS NOT NULL "
            "AND access_duration_days > 0"
            ")",
        )


def downgrade() -> None:
    bind = op.get_bind()
    non_default_plan_durations = bind.scalar(
        sa.text(
            "SELECT count(*) FROM contact_access_fee_plans "
            "WHERE access_duration_days != 5"
        )
    )
    non_default_order_durations = bind.scalar(
        sa.text(
            "SELECT count(*) FROM payment_orders "
            "WHERE purchase_type = 'listing_contact_access' "
            "AND access_duration_days != 5"
        )
    )
    if non_default_plan_durations or non_default_order_durations:
        raise RuntimeError(
            "Cannot downgrade contact-access durations other than five days; "
            "the previous schema cannot represent those terms."
        )

    with op.batch_alter_table("payment_orders") as batch_op:
        batch_op.drop_constraint(
            "ck_payment_orders_purchase_references_valid",
            type_="check",
        )
        batch_op.create_check_constraint(
            "ck_payment_orders_purchase_references_valid",
            "("
            "purchase_type = 'listing_publication' "
            "AND fee_plan_id IS NOT NULL "
            "AND contact_access_fee_plan_id IS NULL "
            "AND validity_days IS NOT NULL "
            "AND validity_days > 0 "
            "AND access_duration_days IS NULL"
            ") OR ("
            "purchase_type = 'listing_contact_access' "
            "AND fee_plan_id IS NULL "
            "AND contact_access_fee_plan_id IS NOT NULL "
            "AND validity_days IS NULL "
            "AND access_duration_days IS NOT NULL "
            "AND access_duration_days > 0 "
            "AND access_duration_days = 5"
            ")",
        )

    if op.get_bind().dialect.name == "sqlite":
        op.execute(
            "DROP TRIGGER IF EXISTS trg_contact_access_fee_plans_immutable_terms"
        )
    with op.batch_alter_table("contact_access_fee_plans") as batch_op:
        batch_op.drop_constraint(
            "ck_contact_access_fee_plans_duration_positive",
            type_="check",
        )
        batch_op.drop_column("access_duration_days")
    _create_contact_plan_trigger(include_duration=False)

    _create_package_tables()
    _create_package_triggers()
