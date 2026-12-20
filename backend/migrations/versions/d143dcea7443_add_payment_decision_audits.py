"""add payment decision audits

Revision ID: d143dcea7443
Revises: 4b2a305b81ff
Create Date: 2026-12-20 15:44:53.404709

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d143dcea7443"
down_revision: str | Sequence[str] | None = "4b2a305b81ff"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "payment_decision_audits",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("payment_attempt_id", sa.Uuid(), nullable=False),
        sa.Column("payment_order_id", sa.Uuid(), nullable=False),
        sa.Column("admin_id", sa.Uuid(), nullable=False),
        sa.Column("decision", sa.String(length=20), nullable=False),
        sa.Column("attempt_status_before", sa.String(length=20), nullable=False),
        sa.Column("attempt_status_after", sa.String(length=20), nullable=False),
        sa.Column("order_status_before", sa.String(length=30), nullable=False),
        sa.Column("order_status_after", sa.String(length=30), nullable=False),
        sa.Column(
            "verified_amount",
            sa.Numeric(precision=12, scale=2),
            nullable=True,
        ),
        sa.Column(
            "amount_mismatch_override",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("reason", sa.String(length=1000), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "decision IN ('confirmed', 'rejected')",
            name="ck_payment_decision_audits_decision_valid",
        ),
        sa.CheckConstraint(
            "attempt_status_before = 'pending'",
            name="ck_payment_decision_audits_attempt_before_valid",
        ),
        sa.CheckConstraint(
            "attempt_status_after = decision",
            name="ck_payment_decision_audits_attempt_after_valid",
        ),
        sa.CheckConstraint(
            "order_status_before = 'payment_submitted'",
            name="ck_payment_decision_audits_order_before_valid",
        ),
        sa.CheckConstraint(
            "(decision = 'confirmed' AND order_status_after = 'paid') OR "
            "(decision = 'rejected' AND "
            "order_status_after IN ('awaiting_payment', 'expired'))",
            name="ck_payment_decision_audits_order_after_valid",
        ),
        sa.CheckConstraint(
            "verified_amount IS NULL OR verified_amount > 0",
            name="ck_payment_decision_audits_verified_amount_positive",
        ),
        sa.CheckConstraint(
            "decision != 'confirmed' OR verified_amount IS NOT NULL",
            name="ck_payment_decision_audits_confirmed_amount_required",
        ),
        sa.CheckConstraint(
            "decision != 'rejected' OR verified_amount IS NULL",
            name="ck_payment_decision_audits_rejection_amount_null",
        ),
        sa.CheckConstraint(
            "decision != 'rejected' OR "
            "(reason IS NOT NULL AND length(trim(reason)) > 0)",
            name="ck_payment_decision_audits_rejection_reason_required",
        ),
        sa.CheckConstraint(
            "amount_mismatch_override = false OR ("
            "decision = 'confirmed' AND reason IS NOT NULL "
            "AND length(trim(reason)) > 0"
            ")",
            name="ck_payment_decision_audits_override_reason_required",
        ),
        sa.ForeignKeyConstraint(
            ["admin_id"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["payment_attempt_id"],
            ["payment_attempts.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["payment_order_id"],
            ["payment_orders.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "payment_attempt_id",
            name="uq_payment_decision_audits_attempt",
        ),
    )

    op.create_index(
        "ix_payment_decision_audits_admin_id",
        "payment_decision_audits",
        ["admin_id"],
        unique=False,
    )
    op.create_index(
        "ix_payment_decision_audits_created_at",
        "payment_decision_audits",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_payment_decision_audits_payment_order_id",
        "payment_decision_audits",
        ["payment_order_id"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "ix_payment_decision_audits_payment_order_id",
        table_name="payment_decision_audits",
    )
    op.drop_index(
        "ix_payment_decision_audits_created_at",
        table_name="payment_decision_audits",
    )
    op.drop_index(
        "ix_payment_decision_audits_admin_id",
        table_name="payment_decision_audits",
    )
    op.drop_table("payment_decision_audits")
