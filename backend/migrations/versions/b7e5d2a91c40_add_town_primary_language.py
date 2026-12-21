"""Add town primary language.

Revision ID: b7e5d2a91c40
Revises: 8d42b67c1a90
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7e5d2a91c40"
down_revision: str | Sequence[str] | None = "8d42b67c1a90"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "towns",
        sa.Column(
            "primary_language",
            sa.String(length=2),
            sa.CheckConstraint(
                "primary_language IN ('om', 'am', 'en')",
                name="ck_towns_primary_language_valid",
            ),
            server_default=sa.text("'om'"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("towns", "primary_language")
