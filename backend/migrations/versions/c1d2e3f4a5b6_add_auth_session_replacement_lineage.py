"""add auth session replacement lineage

Revision ID: c1d2e3f4a5b6
Revises: b7e4c1d9a2f6
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c1d2e3f4a5b6"
down_revision: str | Sequence[str] | None = "b7e4c1d9a2f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "auth_sessions",
        sa.Column("replaced_by_session_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_auth_sessions_replaced_by_session_id",
        "auth_sessions",
        "auth_sessions",
        ["replaced_by_session_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_unique_constraint(
        "uq_auth_sessions_replaced_by_session_id",
        "auth_sessions",
        ["replaced_by_session_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_auth_sessions_replaced_by_session_id",
        "auth_sessions",
        type_="unique",
    )
    op.drop_constraint(
        "fk_auth_sessions_replaced_by_session_id",
        "auth_sessions",
        type_="foreignkey",
    )
    op.drop_column("auth_sessions", "replaced_by_session_id")
