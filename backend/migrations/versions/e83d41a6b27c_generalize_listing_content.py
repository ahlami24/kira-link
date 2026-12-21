"""Generalize listing titles, descriptions, and rental terms.

Revision ID: e83d41a6b27c
Revises: c4c6a9c8b17f
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e83d41a6b27c"
down_revision: str | Sequence[str] | None = "c4c6a9c8b17f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_LEGACY_SNAPSHOT_FIELDS = (
    "property_type_id",
    "area_id",
    "monthly_rent",
    "size_sqm",
    "seating_capacity",
    "description",
    "location_detail",
)
_CURRENT_SNAPSHOT_FIELDS = (
    "property_type_id",
    "area_id",
    "title",
    "description_locale",
    "rent_amount",
    "rent_period",
    "size_sqm",
    "seating_capacity",
    "description",
    "location_detail",
)


def _snapshot_check(
    column: str,
    fields: tuple[str, ...],
    required_text_fields: tuple[str, ...],
    *,
    dialect_name: str,
) -> str:
    if dialect_name == "sqlite":
        checks = [
            f"json_type({column}) = 'object'",
            *(f"json_type({column}, '$.{field}') IS NOT NULL" for field in fields),
            *(
                f"json_type({column}, '$.{field}') = 'text'"
                for field in required_text_fields
            ),
            *(
                f"json_type({column}, '$.{field}') IN ('text', 'null')"
                for field in ("size_sqm", "location_detail")
            ),
            f"json_type({column}, '$.seating_capacity') IN ('integer', 'null')",
        ]
    else:
        fields_sql = ", ".join(f"'{field}'" for field in fields)
        checks = [
            f"jsonb_typeof({column}) = 'object'",
            f"{column} ?& ARRAY[{fields_sql}]",
            *(
                f"jsonb_typeof({column}->'{field}') = 'string'"
                for field in required_text_fields
            ),
            *(
                f"jsonb_typeof({column}->'{field}') IN ('string', 'null')"
                for field in ("size_sqm", "location_detail")
            ),
            f"jsonb_typeof({column}->'seating_capacity') IN ('number', 'null')",
        ]

    return " AND ".join(checks)


def _revision_snapshot_check(column: str, *, dialect_name: str) -> str:
    legacy = _snapshot_check(
        column,
        _LEGACY_SNAPSHOT_FIELDS,
        ("property_type_id", "area_id", "monthly_rent", "description"),
        dialect_name=dialect_name,
    )
    current = _snapshot_check(
        column,
        _CURRENT_SNAPSHOT_FIELDS,
        (
            "property_type_id",
            "area_id",
            "title",
            "description_locale",
            "rent_amount",
            "rent_period",
            "description",
        ),
        dialect_name=dialect_name,
    )
    return f"({legacy}) OR ({current})"


def _set_revision_snapshot_checks(
    *,
    accept_legacy: bool,
    snapshot_schema_version_default: int,
) -> None:
    dialect_name = op.get_bind().dialect.name
    with op.batch_alter_table("listing_revisions") as batch_op:
        batch_op.alter_column(
            "snapshot_schema_version",
            existing_type=sa.Integer(),
            server_default=sa.text(str(snapshot_schema_version_default)),
        )
        batch_op.drop_constraint(
            "ck_listing_revisions_base_snapshot_fields",
            type_="check",
        )
        batch_op.drop_constraint(
            "ck_listing_revisions_proposed_snapshot_fields",
            type_="check",
        )
        for field in ("base_snapshot", "proposed_snapshot"):
            check = (
                _revision_snapshot_check(field, dialect_name=dialect_name)
                if accept_legacy
                else _snapshot_check(
                    field,
                    _LEGACY_SNAPSHOT_FIELDS,
                    ("property_type_id", "area_id", "monthly_rent", "description"),
                    dialect_name=dialect_name,
                )
            )
            batch_op.create_check_constraint(
                f"ck_listing_revisions_{field}_fields",
                check,
            )


def _backfill_listing_content() -> None:
    op.execute(
        """
        UPDATE listings
        SET title = COALESCE(
                NULLIF(trim(substr(description, 1, 255)), ''),
                'Untitled listing'
            ),
            description_locale = 'om',
            rent_amount = monthly_rent,
            rent_period = 'monthly'
        """
    )


def upgrade() -> None:
    dialect_name = op.get_bind().dialect.name
    if dialect_name not in {"sqlite", "postgresql"}:
        raise RuntimeError(
            f"Listing content migrations are not supported on {dialect_name}."
        )

    op.add_column("listings", sa.Column("title", sa.String(255), nullable=True))
    op.add_column(
        "listings",
        sa.Column("description_locale", sa.String(2), nullable=True),
    )
    op.add_column(
        "listings",
        sa.Column("rent_amount", sa.Numeric(12, 2), nullable=True),
    )
    op.add_column(
        "listings",
        sa.Column("rent_period", sa.String(10), nullable=True),
    )
    _backfill_listing_content()

    with op.batch_alter_table("listings") as batch_op:
        batch_op.alter_column(
            "title",
            existing_type=sa.String(255),
            nullable=False,
            server_default=sa.text("'Untitled listing'"),
        )
        batch_op.alter_column(
            "description_locale",
            existing_type=sa.String(2),
            nullable=False,
            server_default=sa.text("'om'"),
        )
        batch_op.alter_column(
            "rent_amount",
            existing_type=sa.Numeric(12, 2),
            nullable=False,
        )
        batch_op.alter_column(
            "rent_period",
            existing_type=sa.String(10),
            nullable=False,
            server_default=sa.text("'monthly'"),
        )
        batch_op.drop_constraint(
            "ck_listings_monthly_rent_positive",
            type_="check",
        )
        batch_op.drop_column("monthly_rent")
        batch_op.create_check_constraint(
            "ck_listings_title_nonempty",
            "length(trim(title)) > 0",
        )
        batch_op.create_check_constraint(
            "ck_listings_description_locale_valid",
            "description_locale IN ('om', 'am', 'en')",
        )
        batch_op.create_check_constraint(
            "ck_listings_rent_amount_positive",
            "rent_amount > 0",
        )
        batch_op.create_check_constraint(
            "ck_listings_rent_period_valid",
            "rent_period IN ('hourly', 'daily', 'weekly', 'monthly', 'yearly')",
        )

    _set_revision_snapshot_checks(
        accept_legacy=True,
        snapshot_schema_version_default=2,
    )


def downgrade() -> None:
    bind = op.get_bind()
    dialect_name = bind.dialect.name

    non_monthly_count = bind.scalar(
        sa.text("SELECT count(*) FROM listings WHERE rent_period != 'monthly'"),
    )
    non_legacy_content_count = bind.scalar(
        sa.text(
            """
            SELECT count(*)
            FROM listings
            WHERE description_locale != 'om'
               OR title != COALESCE(
                    NULLIF(trim(substr(description, 1, 255)), ''),
                    'Untitled listing'
               )
            """
        ),
    )
    if dialect_name == "sqlite":
        current_snapshot_count = bind.scalar(
            sa.text(
                "SELECT count(*) FROM listing_revisions "
                "WHERE json_type(base_snapshot, '$.rent_amount') IS NOT NULL "
                "OR json_type(proposed_snapshot, '$.rent_amount') IS NOT NULL"
            ),
        )
    else:
        current_snapshot_count = bind.scalar(
            sa.text(
                "SELECT count(*) FROM listing_revisions "
                "WHERE base_snapshot ? 'rent_amount' "
                "OR proposed_snapshot ? 'rent_amount'"
            ),
        )

    if non_monthly_count or non_legacy_content_count or current_snapshot_count:
        raise RuntimeError(
            "Cannot downgrade while listing content or revisions use the new format."
        )

    _set_revision_snapshot_checks(
        accept_legacy=False,
        snapshot_schema_version_default=1,
    )

    op.add_column(
        "listings",
        sa.Column("monthly_rent", sa.Numeric(12, 2), nullable=True),
    )
    op.execute("UPDATE listings SET monthly_rent = rent_amount")

    with op.batch_alter_table("listings") as batch_op:
        batch_op.alter_column(
            "monthly_rent",
            existing_type=sa.Numeric(12, 2),
            nullable=False,
        )
        for constraint_name in (
            "ck_listings_title_nonempty",
            "ck_listings_description_locale_valid",
            "ck_listings_rent_amount_positive",
            "ck_listings_rent_period_valid",
        ):
            batch_op.drop_constraint(constraint_name, type_="check")
        batch_op.drop_column("title")
        batch_op.drop_column("description_locale")
        batch_op.drop_column("rent_amount")
        batch_op.drop_column("rent_period")
        batch_op.create_check_constraint(
            "ck_listings_monthly_rent_positive",
            "monthly_rent > 0",
        )
