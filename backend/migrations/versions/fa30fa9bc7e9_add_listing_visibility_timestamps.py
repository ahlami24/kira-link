"""add listing visibility timestamps

Revision ID: fa30fa9bc7e9
Revises: bbb43174d621
Create Date: 2026-12-16 17:40:54.277343
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "fa30fa9bc7e9"
down_revision: str | Sequence[str] | None = "bbb43174d621"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add listing expiration, hold, and rental timestamps."""

    op.add_column(
        "listings",
        sa.Column(
            "expires_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )

    op.add_column(
        "listings",
        sa.Column(
            "hold_expires_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )

    op.add_column(
        "listings",
        sa.Column(
            "rented_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )


def downgrade() -> None:
    """Remove listing visibility timestamps."""

    op.drop_column("listings", "rented_at")
    op.drop_column("listings", "hold_expires_at")
    op.drop_column("listings", "expires_at")
