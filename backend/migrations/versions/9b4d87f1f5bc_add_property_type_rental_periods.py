"""add property type rental periods

Revision ID: 9b4d87f1f5bc
Revises: 93946907bdc4
Create Date: 2026-12-23 09:06:00.427403
"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9b4d87f1f5bc"
down_revision: str | Sequence[str] | None = "93946907bdc4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


RENTAL_PERIODS = ("hourly", "daily", "weekly", "monthly", "yearly")


def upgrade() -> None:
    op.create_table(
        "property_type_rental_periods",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
        ),
        sa.Column(
            "property_type_id",
            sa.Uuid(),
            nullable=False,
        ),
        sa.Column(
            "period",
            sa.String(length=10),
            nullable=False,
        ),
        sa.Column(
            "display_order",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "period IN ('hourly', 'daily', 'weekly', 'monthly', 'yearly')",
            name="ck_property_type_rental_periods_valid_period",
        ),
        sa.CheckConstraint(
            "display_order >= 0",
            name="ck_property_type_rental_periods_display_order_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["property_type_id"],
            ["property_types.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "property_type_id",
            "period",
            name="uq_property_type_rental_periods_type_period",
        ),
    )

    op.create_index(
        "ix_property_type_rental_periods_type_order",
        "property_type_rental_periods",
        ["property_type_id", "display_order"],
        unique=False,
    )

    bind = op.get_bind()

    property_types = bind.execute(sa.text("SELECT id FROM property_types")).fetchall()

    rental_period_table = sa.table(
        "property_type_rental_periods",
        sa.column("id", sa.Uuid()),
        sa.column("property_type_id", sa.Uuid()),
        sa.column("period", sa.String(length=10)),
        sa.column("display_order", sa.Integer()),
        sa.column("is_active", sa.Boolean()),
    )

    op.bulk_insert(
        rental_period_table,
        [
            {
                "id": uuid.uuid4(),
                "property_type_id": property_type.id,
                "period": period,
                "display_order": order,
                "is_active": True,
            }
            for property_type in property_types
            for order, period in enumerate(RENTAL_PERIODS)
        ],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_property_type_rental_periods_type_order",
        table_name="property_type_rental_periods",
    )
    op.drop_table("property_type_rental_periods")
