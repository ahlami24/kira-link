"""Add per-listing contact-access purchases.

Revision ID: c4c6a9c8b17f
Revises: 91c2d7e4a6b8
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c4c6a9c8b17f"
down_revision: str | Sequence[str] | None = "91c2d7e4a6b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_IMMUTABILITY_FUNCTION = "prevent_contact_access_fee_plan_terms_update"


def _create_sqlite_trigger() -> None:
    op.execute(
        """
        CREATE TRIGGER trg_contact_access_fee_plans_immutable_terms
        BEFORE UPDATE OF version, amount, currency
        ON contact_access_fee_plans
        FOR EACH ROW
        WHEN NEW.version IS NOT OLD.version
          OR NEW.amount IS NOT OLD.amount
          OR NEW.currency IS NOT OLD.currency
        BEGIN
            SELECT RAISE(ABORT, 'contact access fee plan terms are immutable');
        END;
        """
    )


def _create_postgresql_trigger() -> None:
    op.execute(
        f"""
        CREATE FUNCTION {_IMMUTABILITY_FUNCTION}()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF NEW.version IS DISTINCT FROM OLD.version
               OR NEW.amount IS DISTINCT FROM OLD.amount
               OR NEW.currency IS DISTINCT FROM OLD.currency
            THEN
                RAISE EXCEPTION 'contact access fee plan terms are immutable'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        f"""
        CREATE TRIGGER trg_contact_access_fee_plans_immutable_terms
        BEFORE UPDATE ON contact_access_fee_plans
        FOR EACH ROW
        EXECUTE FUNCTION {_IMMUTABILITY_FUNCTION}();
        """
    )


def _drop_immutability_trigger() -> None:
    dialect_name = op.get_bind().dialect.name
    if dialect_name == "sqlite":
        op.execute(
            "DROP TRIGGER IF EXISTS trg_contact_access_fee_plans_immutable_terms"
        )
    elif dialect_name == "postgresql":
        op.execute(
            "DROP TRIGGER IF EXISTS trg_contact_access_fee_plans_immutable_terms "
            "ON contact_access_fee_plans"
        )
        op.execute(f"DROP FUNCTION IF EXISTS {_IMMUTABILITY_FUNCTION}()")


def upgrade() -> None:
    dialect_name = op.get_bind().dialect.name
    if dialect_name not in {"sqlite", "postgresql"}:
        raise RuntimeError(
            f"Contact access migrations are not supported on {dialect_name}."
        )

    currency_constraint = (
        sa.CheckConstraint(
            "currency GLOB '[A-Z][A-Z][A-Z]'",
            name="ck_contact_access_fee_plans_currency",
        )
        if dialect_name == "sqlite"
        else sa.CheckConstraint(
            "currency ~ '^[A-Z]{3}$'",
            name="ck_contact_access_fee_plans_currency",
        )
    )

    op.create_table(
        "contact_access_fee_plans",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column(
            "currency",
            sa.String(length=3),
            server_default=sa.text("'ETB'"),
            nullable=False,
        ),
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
            name="ck_contact_access_fee_plans_version_positive",
        ),
        sa.CheckConstraint(
            "amount > 0",
            name="ck_contact_access_fee_plans_amount_positive",
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_contact_access_fee_plans_currency_valid",
        ),
        currency_constraint,
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("version", name="uq_contact_access_fee_plans_version"),
    )
    op.create_index(
        "uq_contact_access_fee_plans_active",
        "contact_access_fee_plans",
        ["is_active"],
        unique=True,
        postgresql_where=sa.text("is_active = true"),
        sqlite_where=sa.text("is_active = true"),
    )

    with op.batch_alter_table("payment_orders") as batch_op:
        batch_op.add_column(
            sa.Column(
                "purchase_type",
                sa.String(length=30),
                server_default=sa.text("'listing_publication'"),
                nullable=False,
            ),
        )
        batch_op.add_column(
            sa.Column("contact_access_fee_plan_id", sa.Uuid(), nullable=True),
        )
        batch_op.add_column(
            sa.Column("access_duration_days", sa.Integer(), nullable=True),
        )
        batch_op.alter_column(
            "fee_plan_id",
            existing_type=sa.Uuid(),
            nullable=True,
        )
        batch_op.alter_column(
            "validity_days",
            existing_type=sa.Integer(),
            nullable=True,
        )
        batch_op.create_foreign_key(
            "fk_payment_orders_contact_access_fee_plan",
            "contact_access_fee_plans",
            ["contact_access_fee_plan_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_check_constraint(
            "ck_payment_orders_purchase_type_valid",
            "purchase_type IN ('listing_publication', 'listing_contact_access')",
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

    op.create_table(
        "contact_access",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("listing_id", sa.Uuid(), nullable=False),
        sa.Column("payment_order_id", sa.Uuid(), nullable=False),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "expires_at > granted_at",
            name="ck_contact_access_expiration_after_grant",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["listing_id"],
            ["listings.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["payment_order_id"],
            ["payment_orders.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "payment_order_id",
            name="uq_contact_access_payment_order",
        ),
    )
    op.create_index(
        "ix_contact_access_user_listing_expires",
        "contact_access",
        ["user_id", "listing_id", "expires_at"],
    )
    op.create_index(
        "ix_contact_access_listing_id",
        "contact_access",
        ["listing_id"],
    )

    if dialect_name == "sqlite":
        _create_sqlite_trigger()
    else:
        _create_postgresql_trigger()


def downgrade() -> None:
    bind = op.get_bind()
    contact_access_count = bind.scalar(
        sa.text("SELECT count(*) FROM contact_access"),
    )
    contact_order_count = bind.scalar(
        sa.text(
            "SELECT count(*) FROM payment_orders "
            "WHERE purchase_type = 'listing_contact_access'"
        ),
    )
    plan_count = bind.scalar(
        sa.text("SELECT count(*) FROM contact_access_fee_plans"),
    )
    if contact_access_count or contact_order_count or plan_count:
        raise RuntimeError(
            "Cannot downgrade while contact-access purchases or fee plans exist."
        )

    _drop_immutability_trigger()
    op.drop_index("ix_contact_access_listing_id", table_name="contact_access")
    op.drop_index(
        "ix_contact_access_user_listing_expires",
        table_name="contact_access",
    )
    op.drop_table("contact_access")

    with op.batch_alter_table("payment_orders") as batch_op:
        batch_op.drop_constraint(
            "ck_payment_orders_purchase_references_valid",
            type_="check",
        )
        batch_op.drop_constraint(
            "ck_payment_orders_purchase_type_valid",
            type_="check",
        )
        batch_op.drop_constraint(
            "fk_payment_orders_contact_access_fee_plan",
            type_="foreignkey",
        )
        batch_op.drop_column("access_duration_days")
        batch_op.drop_column("contact_access_fee_plan_id")
        batch_op.drop_column("purchase_type")
        batch_op.alter_column(
            "fee_plan_id",
            existing_type=sa.Uuid(),
            nullable=False,
        )
        batch_op.alter_column(
            "validity_days",
            existing_type=sa.Integer(),
            nullable=False,
        )

    op.drop_index(
        "uq_contact_access_fee_plans_active",
        table_name="contact_access_fee_plans",
        postgresql_where=sa.text("is_active = true"),
        sqlite_where=sa.text("is_active = true"),
    )
    op.drop_table("contact_access_fee_plans")
