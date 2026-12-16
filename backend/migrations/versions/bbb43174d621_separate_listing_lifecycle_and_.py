"""separate listing lifecycle and availability

Revision ID: bbb43174d621
Revises: 0c73f8fe0065
Create Date: 2026-12-16 17:07:50.336778
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "bbb43174d621"
down_revision: str | Sequence[str] | None = "0c73f8fe0065"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Separate listing lifecycle and availability statuses."""

    # 1. Add nullable columns first so existing rows remain valid.
    op.add_column(
        "listings",
        sa.Column("lifecycle_status", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "listings",
        sa.Column("availability_status", sa.String(length=20), nullable=True),
    )

    # 2. Preserve the closest equivalent meaning of every old status.
    op.execute(
        """
        UPDATE listings
        SET
            lifecycle_status = CASE status
                WHEN 'pending' THEN 'pending_review'
                WHEN 'active' THEN 'published'
                WHEN 'rejected' THEN 'rejected'
                WHEN 'rented' THEN 'published'
                WHEN 'archived' THEN 'archived'
            END,
            availability_status = CASE status
                WHEN 'rented' THEN 'rented'
                ELSE 'available'
            END
        """
    )

    # 3. Apply defaults and NOT NULL after backfilling existing rows.
    op.alter_column(
        "listings",
        "lifecycle_status",
        existing_type=sa.String(length=20),
        nullable=False,
        server_default=sa.text("'pending_review'"),
    )
    op.alter_column(
        "listings",
        "availability_status",
        existing_type=sa.String(length=20),
        nullable=False,
        server_default=sa.text("'available'"),
    )

    # 4. Add database constraints matching the SQLAlchemy model.
    op.create_check_constraint(
        "ck_listings_valid_lifecycle_status",
        "listings",
        """
        lifecycle_status IN (
            'draft',
            'pending_review',
            'rejected',
            'approved_unpaid',
            'published',
            'expired',
            'archived'
        )
        """,
    )
    op.create_check_constraint(
        "ck_listings_valid_availability_status",
        "listings",
        "availability_status IN ('available', 'rented', 'unavailable')",
    )

    # 5. Replace the old status index with the two new indexes.
    op.drop_index("ix_listings_status", table_name="listings")
    op.create_index(
        "ix_listings_lifecycle_status",
        "listings",
        ["lifecycle_status"],
        unique=False,
    )
    op.create_index(
        "ix_listings_availability_status",
        "listings",
        ["availability_status"],
        unique=False,
    )

    # 6. Remove the old status constraint and column.
    op.drop_constraint(
        "ck_listings_valid_status",
        "listings",
        type_="check",
    )
    op.drop_column("listings", "status")


def downgrade() -> None:
    """Restore the previous single listing status."""

    # 1. Recreate the old status column.
    op.add_column(
        "listings",
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=True,
            server_default=sa.text("'pending'"),
        ),
    )

    # 2. Map the new status combinations to their closest old equivalents.
    # This conversion is lossy because the new model has more states.
    op.execute(
        """
        UPDATE listings
        SET status = CASE
            WHEN lifecycle_status = 'rejected' THEN 'rejected'
            WHEN lifecycle_status = 'archived' THEN 'archived'
            WHEN availability_status = 'rented' THEN 'rented'
            WHEN lifecycle_status IN (
                'published',
                'approved_unpaid',
                'expired'
            ) THEN 'active'
            ELSE 'pending'
        END
        """
    )

    op.alter_column(
        "listings",
        "status",
        existing_type=sa.String(length=20),
        nullable=False,
        server_default=sa.text("'pending'"),
    )

    # 3. Remove new indexes and constraints.
    op.drop_index(
        "ix_listings_lifecycle_status",
        table_name="listings",
    )
    op.drop_index(
        "ix_listings_availability_status",
        table_name="listings",
    )

    op.drop_constraint(
        "ck_listings_valid_lifecycle_status",
        "listings",
        type_="check",
    )
    op.drop_constraint(
        "ck_listings_valid_availability_status",
        "listings",
        type_="check",
    )

    # 4. Restore the old constraint and index.
    op.create_check_constraint(
        "ck_listings_valid_status",
        "listings",
        "status IN ('pending', 'active', 'rejected', 'rented', 'archived')",
    )
    op.create_index(
        "ix_listings_status",
        "listings",
        ["status"],
        unique=False,
    )

    # 5. Remove the new columns.
    op.drop_column("listings", "availability_status")
    op.drop_column("listings", "lifecycle_status")
