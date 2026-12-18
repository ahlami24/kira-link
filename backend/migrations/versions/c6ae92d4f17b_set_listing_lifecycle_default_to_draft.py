"""set new listing lifecycle default to draft

Revision ID: c6ae92d4f17b
Revises: fa30fa9bc7e9
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c6ae92d4f17b"
down_revision: str | Sequence[str] | None = "fa30fa9bc7e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Set the default lifecycle status for new listings to draft."""

    op.alter_column(
        "listings",
        "lifecycle_status",
        existing_type=sa.String(length=20),
        existing_nullable=False,
        existing_server_default=sa.text("'pending_review'"),
        server_default=sa.text("'draft'"),
    )


def downgrade() -> None:
    """Restore the pending-review default for new listings."""

    op.alter_column(
        "listings",
        "lifecycle_status",
        existing_type=sa.String(length=20),
        existing_nullable=False,
        existing_server_default=sa.text("'draft'"),
        server_default=sa.text("'pending_review'"),
    )
