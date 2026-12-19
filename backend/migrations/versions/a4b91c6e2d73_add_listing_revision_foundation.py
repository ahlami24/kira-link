"""Add listing revision foundation.

Revision ID: a4b91c6e2d73
Revises: d1f6c3a9e27b
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a4b91c6e2d73"
down_revision: str | Sequence[str] | None = "d1f6c3a9e27b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SNAPSHOT_FIELDS = (
    "property_type_id",
    "area_id",
    "monthly_rent",
    "size_sqm",
    "seating_capacity",
    "description",
    "location_detail",
)


def _snapshot_check(column: str, dialect_name: str) -> str:
    if dialect_name == "sqlite":
        checks = [
            f"json_type({column}) = 'object'",
            *(
                f"json_type({column}, '$.{field}') IS NOT NULL"
                for field in SNAPSHOT_FIELDS
            ),
            *(
                f"json_type({column}, '$.{field}') = 'text'"
                for field in (
                    "property_type_id",
                    "area_id",
                    "monthly_rent",
                    "description",
                )
            ),
            *(
                f"json_type({column}, '$.{field}') IN ('text', 'null')"
                for field in ("size_sqm", "location_detail")
            ),
            f"json_type({column}, '$.seating_capacity') IN ('integer', 'null')",
        ]
    else:
        fields = ", ".join(f"'{field}'" for field in SNAPSHOT_FIELDS)
        checks = [
            f"jsonb_typeof({column}) = 'object'",
            f"{column} ?& ARRAY[{fields}]",
            *(
                f"jsonb_typeof({column}->'{field}') = 'string'"
                for field in (
                    "property_type_id",
                    "area_id",
                    "monthly_rent",
                    "description",
                )
            ),
            *(
                f"jsonb_typeof({column}->'{field}') IN ('string', 'null')"
                for field in ("size_sqm", "location_detail")
            ),
            f"jsonb_typeof({column}->'seating_capacity') IN ('number', 'null')",
        ]

    return " AND ".join(checks)


def upgrade() -> None:
    dialect_name = op.get_context().dialect.name
    if dialect_name == "sqlite":
        op.execute(
            "ALTER TABLE listings ADD COLUMN content_version BIGINT "
            "NOT NULL DEFAULT 1 CONSTRAINT "
            "ck_listings_content_version_positive "
            "CHECK (content_version > 0)"
        )
    else:
        op.add_column(
            "listings",
            sa.Column(
                "content_version",
                sa.BigInteger(),
                server_default=sa.text("1"),
                nullable=False,
            ),
        )
        op.create_check_constraint(
            "ck_listings_content_version_positive",
            "listings",
            "content_version > 0",
        )

    op.create_table(
        "listing_revisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("listing_id", sa.Uuid(), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        sa.Column("supersedes_revision_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("base_listing_version", sa.BigInteger(), nullable=False),
        sa.Column(
            "snapshot_schema_version",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column(
            "base_snapshot",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=False,
        ),
        sa.Column(
            "proposed_snapshot",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stale_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stale_reason", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "revision_number > 0",
            name="ck_listing_revisions_revision_number_positive",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'pending_review', 'rejected', 'stale', 'applied')",
            name="ck_listing_revisions_valid_status",
        ),
        sa.CheckConstraint(
            "base_listing_version > 0",
            name="ck_listing_revisions_base_version_positive",
        ),
        sa.CheckConstraint(
            "snapshot_schema_version > 0",
            name="ck_listing_revisions_schema_version_positive",
        ),
        sa.CheckConstraint(
            _snapshot_check("base_snapshot", dialect_name),
            name="ck_listing_revisions_base_snapshot_fields",
        ),
        sa.CheckConstraint(
            _snapshot_check("proposed_snapshot", dialect_name),
            name="ck_listing_revisions_proposed_snapshot_fields",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            ondelete="RESTRICT",
            name="fk_listing_revisions_created_by_id_users",
        ),
        sa.ForeignKeyConstraint(
            ["listing_id"],
            ["listings.id"],
            ondelete="RESTRICT",
            name="fk_listing_revisions_listing_id_listings",
        ),
        sa.ForeignKeyConstraint(
            ["supersedes_revision_id", "listing_id"],
            ["listing_revisions.id", "listing_revisions.listing_id"],
            ondelete="RESTRICT",
            name="fk_listing_revisions_supersedes_same_listing",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "id",
            "listing_id",
            name="uq_listing_revisions_id_listing",
        ),
        sa.UniqueConstraint(
            "listing_id",
            "revision_number",
            name="uq_listing_revisions_listing_revision_number",
        ),
    )
    op.create_index(
        "uq_listing_revisions_one_active_per_listing",
        "listing_revisions",
        ["listing_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('draft', 'pending_review')"),
        sqlite_where=sa.text("status IN ('draft', 'pending_review')"),
    )
    op.create_index(
        "ix_listing_revisions_pending_queue",
        "listing_revisions",
        ["status", "submitted_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_listing_revisions_owner_history",
        "listing_revisions",
        ["listing_id", "revision_number"],
        unique=False,
    )

    op.create_table(
        "listing_revision_reviews",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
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
            name="ck_listing_revision_reviews_valid_decision",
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
            name="ck_listing_revision_reviews_reason_matches_decision",
        ),
        sa.ForeignKeyConstraint(
            ["admin_id"],
            ["users.id"],
            ondelete="RESTRICT",
            name="fk_listing_revision_reviews_admin_id_users",
        ),
        sa.ForeignKeyConstraint(
            ["revision_id"],
            ["listing_revisions.id"],
            ondelete="RESTRICT",
            name="fk_listing_revision_reviews_revision_id_listing_revisions",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "revision_id",
            name="uq_listing_revision_reviews_revision_id",
        ),
    )
    op.create_index(
        "ix_listing_revision_reviews_admin_id",
        "listing_revision_reviews",
        ["admin_id"],
        unique=False,
    )


def downgrade() -> None:
    dialect_name = op.get_context().dialect.name

    op.drop_index(
        "ix_listing_revision_reviews_admin_id",
        table_name="listing_revision_reviews",
    )
    op.drop_table("listing_revision_reviews")

    op.drop_index(
        "ix_listing_revisions_owner_history",
        table_name="listing_revisions",
    )
    op.drop_index(
        "ix_listing_revisions_pending_queue",
        table_name="listing_revisions",
    )
    op.drop_index(
        "uq_listing_revisions_one_active_per_listing",
        table_name="listing_revisions",
    )
    op.drop_table("listing_revisions")

    if dialect_name == "sqlite":
        op.drop_column("listings", "content_version")
    else:
        op.drop_constraint(
            "ck_listings_content_version_positive",
            "listings",
            type_="check",
        )
        op.drop_column("listings", "content_version")
