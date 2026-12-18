"""create listing review history

Revision ID: d1f6c3a9e27b
Revises: c6ae92d4f17b
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d1f6c3a9e27b"
down_revision: str | Sequence[str] | None = "c6ae92d4f17b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create append-only listing review history."""

    op.create_table(
        "listing_reviews",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("listing_id", sa.Uuid(), nullable=False),
        sa.Column("admin_id", sa.Uuid(), nullable=False),
        sa.Column("decision", sa.String(length=10), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "decision IN ('approved', 'rejected')",
            name="ck_listing_reviews_valid_decision",
        ),
        sa.CheckConstraint(
            """
            (decision = 'approved' AND reason IS NULL)
            OR (
                decision = 'rejected'
                AND reason IS NOT NULL
                AND length(trim(reason)) > 0
                AND length(reason) <= 1000
            )
            """,
            name="ck_listing_reviews_reason_matches_decision",
        ),
        sa.ForeignKeyConstraint(
            ["admin_id"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["listing_id"],
            ["listings.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_listing_reviews_listing_created_at",
        "listing_reviews",
        ["listing_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_listing_reviews_admin_id",
        "listing_reviews",
        ["admin_id"],
        unique=False,
    )


def downgrade() -> None:
    """Drop listing review history."""

    op.drop_index(
        "ix_listing_reviews_admin_id",
        table_name="listing_reviews",
    )
    op.drop_index(
        "ix_listing_reviews_listing_created_at",
        table_name="listing_reviews",
    )
    op.drop_table("listing_reviews")
