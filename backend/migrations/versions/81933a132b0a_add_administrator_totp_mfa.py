"""add administrator totp mfa

Revision ID: 81933a132b0a
Revises: cd672751b5ed
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "81933a132b0a"
down_revision: str | Sequence[str] | None = "cd672751b5ed"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add administrator TOTP enrollment and session verification fields."""
    op.add_column(
        "users",
        sa.Column("totp_pending_secret_encrypted", sa.String(length=512)),
    )
    op.add_column(
        "users",
        sa.Column("totp_pending_secret_created_at", sa.DateTime(timezone=True)),
    )
    op.add_column(
        "users",
        sa.Column("totp_secret_encrypted", sa.String(length=512)),
    )
    op.add_column(
        "users",
        sa.Column("totp_enabled_at", sa.DateTime(timezone=True)),
    )
    op.add_column(
        "users",
        sa.Column("totp_last_counter", sa.BigInteger()),
    )

    op.create_check_constraint(
        "ck_users_totp_pending_pair",
        "users",
        "(totp_pending_secret_encrypted IS NULL) = "
        "(totp_pending_secret_created_at IS NULL)",
    )
    op.create_check_constraint(
        "ck_users_totp_active_pair",
        "users",
        "(totp_secret_encrypted IS NULL AND totp_enabled_at IS NULL "
        "AND totp_last_counter IS NULL) OR "
        "(totp_secret_encrypted IS NOT NULL AND totp_enabled_at IS NOT NULL "
        "AND totp_last_counter IS NOT NULL)",
    )

    op.add_column(
        "auth_sessions",
        sa.Column("admin_mfa_verified_at", sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    """Remove administrator TOTP fields."""
    op.drop_column("auth_sessions", "admin_mfa_verified_at")

    op.drop_constraint(
        "ck_users_totp_active_pair",
        "users",
        type_="check",
    )
    op.drop_constraint(
        "ck_users_totp_pending_pair",
        "users",
        type_="check",
    )

    op.drop_column("users", "totp_last_counter")
    op.drop_column("users", "totp_enabled_at")
    op.drop_column("users", "totp_secret_encrypted")
    op.drop_column("users", "totp_pending_secret_created_at")
    op.drop_column("users", "totp_pending_secret_encrypted")
