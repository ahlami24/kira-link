"""add payment configuration and audit

Revision ID: 4b2a305b81ff
Revises: 57ce25529d23
Create Date: 2026-12-20 09:13:41.247280

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4b2a305b81ff"
down_revision: str | Sequence[str] | None = "57ce25529d23"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "payment_config_audits",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("payment_window_hours_before", sa.Integer(), nullable=False),
        sa.Column("payment_window_hours_after", sa.Integer(), nullable=False),
        sa.Column("max_payment_attempts_before", sa.Integer(), nullable=False),
        sa.Column("max_payment_attempts_after", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=1000), nullable=False),
        sa.Column("changed_by", sa.Uuid(), nullable=False),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "max_payment_attempts_before > 0 AND max_payment_attempts_after > 0",
            name="ck_payment_config_audits_attempts_positive",
        ),
        sa.CheckConstraint(
            "payment_window_hours_before > 0 AND payment_window_hours_after > 0",
            name="ck_payment_config_audits_window_positive",
        ),
        sa.ForeignKeyConstraint(
            ["changed_by"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_payment_config_audits_changed_at",
        "payment_config_audits",
        ["changed_at"],
        unique=False,
    )

    op.create_index(
        "ix_payment_config_audits_changed_by",
        "payment_config_audits",
        ["changed_by"],
        unique=False,
    )

    op.create_table(
        "payment_configs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "payment_window_hours",
            sa.Integer(),
            server_default=sa.text("24"),
            nullable=False,
        ),
        sa.Column(
            "max_payment_attempts",
            sa.Integer(),
            server_default=sa.text("3"),
            nullable=False,
        ),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "id = 1",
            name="ck_payment_configs_singleton",
        ),
        sa.CheckConstraint(
            "max_payment_attempts > 0",
            name="ck_payment_configs_attempts_positive",
        ),
        sa.CheckConstraint(
            "payment_window_hours > 0",
            name="ck_payment_configs_window_positive",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    # Insert the initial global payment configuration.
    op.bulk_insert(
        sa.table(
            "payment_configs",
            sa.column("id", sa.Integer()),
            sa.column("payment_window_hours", sa.Integer()),
            sa.column("max_payment_attempts", sa.Integer()),
        ),
        [
            {
                "id": 1,
                "payment_window_hours": 24,
                "max_payment_attempts": 3,
            }
        ],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("payment_configs")

    op.drop_index(
        "ix_payment_config_audits_changed_by",
        table_name="payment_config_audits",
    )

    op.drop_index(
        "ix_payment_config_audits_changed_at",
        table_name="payment_config_audits",
    )

    op.drop_table("payment_config_audits")
