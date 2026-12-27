"""add explicit user account status

Revision ID: e2e16a31095b
Revises: de3353841ccc
Create Date: 2026-12-26 11:04:38.546215

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e2e16a31095b"
down_revision: str | Sequence[str] | None = "de3353841ccc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Replace the user active flag with explicit account states."""
    op.add_column(
        "users",
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'active'"),
            nullable=True,
        ),
    )

    op.execute(
        """
        UPDATE users
        SET status = CASE
            WHEN is_active IS TRUE THEN 'active'
            ELSE 'suspended'
        END
        """
    )

    op.alter_column(
        "users",
        "status",
        existing_type=sa.String(length=20),
        nullable=False,
    )

    op.create_check_constraint(
        "ck_users_status_valid",
        "users",
        "status IN ('active', 'suspended', 'deleted')",
    )

    op.drop_column("users", "is_active")


def downgrade() -> None:
    """Restore the legacy boolean account state."""
    op.add_column(
        "users",
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=True,
        ),
    )

    op.execute(
        """
        UPDATE users
        SET is_active = (status = 'active')
        """
    )

    op.alter_column(
        "users",
        "is_active",
        existing_type=sa.Boolean(),
        nullable=False,
    )

    op.drop_constraint(
        "ck_users_status_valid",
        "users",
        type_="check",
    )
    op.drop_column("users", "status")
