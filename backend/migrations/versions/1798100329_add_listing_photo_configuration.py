"""add listing photo configuration and audit

Revision ID: 7f4c2a9d1b63
Revises: 3ca34f21a4df
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7f4c2a9d1b63"
down_revision: str | Sequence[str] | None = "3ca34f21a4df"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "listing_photo_configs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "max_photos",
            sa.Integer(),
            server_default=sa.text("5"),
            nullable=False,
        ),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "id = 1",
            name="ck_listing_photo_configs_singleton",
        ),
        sa.CheckConstraint(
            "max_photos > 0",
            name="ck_listing_photo_configs_max_photos_positive",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "listing_photo_config_audits",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("max_photos_before", sa.Integer(), nullable=False),
        sa.Column("max_photos_after", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=1000), nullable=False),
        sa.Column("changed_by", sa.Uuid(), nullable=False),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "max_photos_before > 0 AND max_photos_after > 0",
            name="ck_listing_photo_config_audits_max_photos_positive",
        ),
        sa.ForeignKeyConstraint(
            ["changed_by"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_listing_photo_config_audits_changed_at",
        "listing_photo_config_audits",
        ["changed_at"],
    )
    op.create_index(
        "ix_listing_photo_config_audits_changed_by",
        "listing_photo_config_audits",
        ["changed_by"],
    )

    op.execute(
        sa.text(
            "INSERT INTO listing_photo_configs (id, max_photos) VALUES (1, 5)"
        )
    )


def downgrade() -> None:
    op.drop_index(
        "ix_listing_photo_config_audits_changed_by",
        table_name="listing_photo_config_audits",
    )
    op.drop_index(
        "ix_listing_photo_config_audits_changed_at",
        table_name="listing_photo_config_audits",
    )
    op.drop_table("listing_photo_config_audits")
    op.drop_table("listing_photo_configs")
