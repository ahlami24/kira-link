"""allow zero listing fee plans

Revision ID: c5021f7f156b
Revises: a9969f6d6e01
Create Date: 2026-12-19 23:01:23.412239

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c5021f7f156b"
down_revision: str | Sequence[str] | None = "a9969f6d6e01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_listing_fee_plans_amount_positive",
        "listing_fee_plans",
        type_="check",
    )

    op.create_check_constraint(
        "ck_listing_fee_plans_amount_nonnegative",
        "listing_fee_plans",
        "amount >= 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_listing_fee_plans_amount_nonnegative",
        "listing_fee_plans",
        type_="check",
    )

    op.create_check_constraint(
        "ck_listing_fee_plans_amount_positive",
        "listing_fee_plans",
        "amount > 0",
    )
