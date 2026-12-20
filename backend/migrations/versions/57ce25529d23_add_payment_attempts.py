"""add payment attempts

Revision ID: 57ce25529d23
Revises: d1b82c6dbc3d
Create Date: 2026-12-20 08:41:32.835958

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "57ce25529d23"
down_revision: str | Sequence[str] | None = "d1b82c6dbc3d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "payment_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("payment_order_id", sa.Uuid(), nullable=False),
        sa.Column("payment_method_id", sa.Uuid(), nullable=False),
        sa.Column("transaction_reference", sa.String(length=255), nullable=False),
        sa.Column("normalized_reference", sa.String(length=255), nullable=False),
        sa.Column("claimed_amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("payer_name", sa.String(length=150), nullable=True),
        sa.Column("payer_phone", sa.String(length=30), nullable=False),
        sa.Column("evidence_storage_key", sa.String(length=500), nullable=True),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column("verified_amount", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("verified_by", sa.Uuid(), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejection_reason", sa.String(length=1000), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'confirmed', 'rejected')",
            name="ck_payment_attempts_status_valid",
        ),
        sa.CheckConstraint(
            "claimed_amount > 0",
            name="ck_payment_attempts_claimed_amount_positive",
        ),
        sa.ForeignKeyConstraint(
            ["payment_method_id"],
            ["payment_methods.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["payment_order_id"],
            ["payment_orders.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["verified_by"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_payment_attempts_payment_order_id",
        "payment_attempts",
        ["payment_order_id"],
        unique=False,
    )

    op.create_index(
        "ix_payment_attempts_status",
        "payment_attempts",
        ["status"],
        unique=False,
    )

    op.create_index(
        "uq_payment_attempts_active_reference",
        "payment_attempts",
        ["payment_method_id", "normalized_reference"],
        unique=True,
        postgresql_where=sa.text("status != 'rejected'"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "uq_payment_attempts_active_reference",
        table_name="payment_attempts",
        postgresql_where=sa.text("status != 'rejected'"),
    )

    op.drop_index(
        "ix_payment_attempts_status",
        table_name="payment_attempts",
    )

    op.drop_index(
        "ix_payment_attempts_payment_order_id",
        table_name="payment_attempts",
    )

    op.drop_table("payment_attempts")
