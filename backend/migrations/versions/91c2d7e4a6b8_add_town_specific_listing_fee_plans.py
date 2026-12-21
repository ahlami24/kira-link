"""Add town-specific listing fee plan scopes.

Revision ID: 91c2d7e4a6b8
Revises: b7e5d2a91c40
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "91c2d7e4a6b8"
down_revision: str | Sequence[str] | None = "b7e5d2a91c40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_GLOBAL_VERSION_INDEX = "uq_listing_fee_plans_global_type_version"
_TOWN_VERSION_INDEX = "uq_listing_fee_plans_town_type_version"
_ACTIVE_GLOBAL_INDEX = "uq_listing_fee_plans_active_global_type"
_ACTIVE_TOWN_INDEX = "uq_listing_fee_plans_active_town_type"


def upgrade() -> None:
    op.drop_index(
        "uq_listing_fee_plans_active_type",
        table_name="listing_fee_plans",
        postgresql_where=sa.text("is_active = true"),
        sqlite_where=sa.text("is_active = true"),
    )

    with op.batch_alter_table("listing_fee_plans") as batch_op:
        batch_op.drop_constraint(
            "uq_listing_fee_plans_type_version",
            type_="unique",
        )
        batch_op.add_column(
            sa.Column("town_id", sa.Uuid(), nullable=True),
        )
        batch_op.create_foreign_key(
            "fk_listing_fee_plans_town_id_towns",
            "towns",
            ["town_id"],
            ["id"],
            ondelete="RESTRICT",
        )

    op.create_index(
        _GLOBAL_VERSION_INDEX,
        "listing_fee_plans",
        ["property_type_id", "version"],
        unique=True,
        postgresql_where=sa.text("town_id IS NULL"),
        sqlite_where=sa.text("town_id IS NULL"),
    )
    op.create_index(
        _TOWN_VERSION_INDEX,
        "listing_fee_plans",
        ["property_type_id", "town_id", "version"],
        unique=True,
        postgresql_where=sa.text("town_id IS NOT NULL"),
        sqlite_where=sa.text("town_id IS NOT NULL"),
    )
    op.create_index(
        _ACTIVE_GLOBAL_INDEX,
        "listing_fee_plans",
        ["property_type_id"],
        unique=True,
        postgresql_where=sa.text("is_active = true AND town_id IS NULL"),
        sqlite_where=sa.text("is_active = true AND town_id IS NULL"),
    )
    op.create_index(
        _ACTIVE_TOWN_INDEX,
        "listing_fee_plans",
        ["property_type_id", "town_id"],
        unique=True,
        postgresql_where=sa.text("is_active = true AND town_id IS NOT NULL"),
        sqlite_where=sa.text("is_active = true AND town_id IS NOT NULL"),
    )


def downgrade() -> None:
    bind = op.get_bind()
    listing_fee_plans = sa.table(
        "listing_fee_plans",
        sa.column("town_id", sa.Uuid()),
    )
    town_plan_count = bind.scalar(
        sa.select(sa.func.count())
        .select_from(listing_fee_plans)
        .where(listing_fee_plans.c.town_id.is_not(None))
    )
    if town_plan_count:
        raise RuntimeError(
            "Cannot downgrade while town-specific listing fee plans exist."
        )

    op.drop_index(_ACTIVE_TOWN_INDEX, table_name="listing_fee_plans")
    op.drop_index(_ACTIVE_GLOBAL_INDEX, table_name="listing_fee_plans")
    op.drop_index(_TOWN_VERSION_INDEX, table_name="listing_fee_plans")
    op.drop_index(_GLOBAL_VERSION_INDEX, table_name="listing_fee_plans")

    with op.batch_alter_table("listing_fee_plans") as batch_op:
        batch_op.drop_constraint(
            "fk_listing_fee_plans_town_id_towns",
            type_="foreignkey",
        )
        batch_op.drop_column("town_id")
        batch_op.create_unique_constraint(
            "uq_listing_fee_plans_type_version",
            ["property_type_id", "version"],
        )

    op.create_index(
        "uq_listing_fee_plans_active_type",
        "listing_fee_plans",
        ["property_type_id"],
        unique=True,
        postgresql_where=sa.text("is_active = true"),
        sqlite_where=sa.text("is_active = true"),
    )
