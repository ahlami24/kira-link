"""add administrator mfa grants, attempts, security audit and demotion trigger

Revision ID: b7e4c1d9a2f6
Revises: 81933a132b0a
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b7e4c1d9a2f6"
down_revision: str | Sequence[str] | None = "81933a132b0a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LIVE_GRANT = sa.text("consumed_at IS NULL AND revoked_at IS NULL")


def _timestamp(name: str, *, nullable: bool = False, now: bool = False) -> sa.Column:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=sa.text("now()") if now else None,
        nullable=nullable,
    )


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "admin_enrollment_grants",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        _timestamp("issued_at", now=True),
        _timestamp("expires_at"),
        _timestamp("consumed_at", nullable=True),
        _timestamp("revoked_at", nullable=True),
        sa.Column("started_session_id", sa.Uuid(), nullable=True),
        sa.Column("operator_identifier", sa.String(length=150), nullable=False),
        sa.CheckConstraint(
            "length(token_hash) = 64",
            name="ck_admin_enrollment_grants_token_hash_length",
        ),
        sa.CheckConstraint(
            "expires_at > issued_at", name="ck_admin_enrollment_grants_expiry"
        ),
        sa.CheckConstraint(
            "consumed_at IS NULL OR revoked_at IS NULL",
            name="ck_admin_enrollment_grants_single_end_state",
        ),
        sa.CheckConstraint(
            "length(trim(operator_identifier)) > 0",
            name="ck_admin_enrollment_grants_operator_not_empty",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["started_session_id"], ["auth_sessions.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_admin_enrollment_grants_token_hash"),
    )
    op.create_index(
        "uq_admin_enrollment_grants_live_user",
        "admin_enrollment_grants",
        ["user_id"],
        unique=True,
        postgresql_where=_LIVE_GRANT,
    )
    op.create_index(
        "ix_admin_enrollment_grants_user_issued",
        "admin_enrollment_grants",
        ["user_id", "issued_at"],
    )
    op.create_index(
        "ix_admin_enrollment_grants_session_id",
        "admin_enrollment_grants",
        ["started_session_id"],
    )

    op.create_table(
        "auth_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("bucket_type", sa.String(length=30), nullable=False),
        sa.Column("bucket_key_hash", sa.String(length=64), nullable=False),
        _timestamp("attempted_at", now=True),
        sa.Column("outcome", sa.String(length=10), nullable=False),
        sa.CheckConstraint(
            "bucket_type IN ('totp_account', 'password_account', "
            "'password_source', 'password_account_source')",
            name="ck_auth_attempts_bucket_type",
        ),
        sa.CheckConstraint(
            "length(bucket_key_hash) = 64",
            name="ck_auth_attempts_bucket_key_hash_length",
        ),
        sa.CheckConstraint(
            "outcome IN ('pending', 'success', 'failure')",
            name="ck_auth_attempts_outcome",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_auth_attempts_bucket_time",
        "auth_attempts",
        ["bucket_type", "bucket_key_hash", "attempted_at"],
    )
    op.create_index("ix_auth_attempts_attempted_at", "auth_attempts", ["attempted_at"])

    op.create_table(
        "security_audit_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        _timestamp("occurred_at", now=True),
        sa.Column("action", sa.String(length=50), nullable=False),
        sa.Column("target_identifier", sa.String(length=64), nullable=False),
        sa.Column("actor_identifier", sa.String(length=150), nullable=False),
        sa.Column(
            "details",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(trim(action)) > 0",
            name="ck_security_audit_events_action_not_empty",
        ),
        sa.CheckConstraint(
            "length(trim(target_identifier)) > 0",
            name="ck_security_audit_events_target_not_empty",
        ),
        sa.CheckConstraint(
            "length(trim(actor_identifier)) > 0",
            name="ck_security_audit_events_actor_not_empty",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_security_audit_events_target_time",
        "security_audit_events",
        ["target_identifier", "occurred_at"],
    )
    op.create_index(
        "ix_security_audit_events_occurred_at",
        "security_audit_events",
        ["occurred_at"],
    )

    # SET search_path FROM CURRENT pins each function to the schema being
    # migrated, whatever search_path the calling session uses later.
    op.execute(
        """
        CREATE FUNCTION prevent_security_audit_event_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path FROM CURRENT
        AS $$
        BEGIN
            RAISE EXCEPTION
                'Security audit events cannot be updated or deleted';
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_security_audit_events_immutable
        BEFORE UPDATE OR DELETE ON security_audit_events
        FOR EACH ROW
        EXECUTE FUNCTION prevent_security_audit_event_mutation()
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_security_audit_events_no_truncate
        BEFORE TRUNCATE ON security_audit_events
        FOR EACH STATEMENT
        EXECUTE FUNCTION prevent_security_audit_event_mutation()
        """
    )

    # Lock order matches the application: user (held by the triggering
    # UPDATE), then refresh tokens, then sessions.
    op.execute(
        """
        CREATE FUNCTION revoke_demoted_admin_access()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path FROM CURRENT
        AS $$
        BEGIN
            UPDATE refresh_tokens
               SET revoked_at = now()
             WHERE revoked_at IS NULL
               AND session_id IN (
                   SELECT id FROM auth_sessions WHERE user_id = NEW.id
               );

            UPDATE auth_sessions
               SET revoked_at = now(), revoke_reason = 'admin_demoted'
             WHERE user_id = NEW.id AND revoked_at IS NULL;

            UPDATE admin_enrollment_grants
               SET revoked_at = now()
             WHERE user_id = NEW.id
               AND consumed_at IS NULL
               AND revoked_at IS NULL;

            -- is_admin is not in this SET list, so the trigger cannot recurse.
            UPDATE users
               SET totp_pending_secret_encrypted = NULL,
                   totp_pending_secret_created_at = NULL
             WHERE id = NEW.id;

            RETURN NULL;
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_users_revoke_demoted_admin_access
        AFTER UPDATE OF is_admin ON users
        FOR EACH ROW
        WHEN (OLD.is_admin AND NOT NEW.is_admin)
        EXECUTE FUNCTION revoke_demoted_admin_access()
        """
    )


def downgrade() -> None:
    """Refuse lossy downgrades, then remove this revision's objects."""
    # The locks stop enrollment, deletion or a new audit event between the
    # checks and the commit.
    op.execute("LOCK TABLE users, security_audit_events IN ACCESS EXCLUSIVE MODE")
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM users WHERE totp_secret_encrypted IS NOT NULL
            ) THEN
                RAISE EXCEPTION
                    'Downgrade refused: active TOTP enrollments would be lost';
            END IF;

            IF EXISTS (SELECT 1 FROM users WHERE status = 'deleted') THEN
                RAISE EXCEPTION
                    'Downgrade refused: deleted accounts could be reactivated';
            END IF;

            IF EXISTS (SELECT 1 FROM security_audit_events) THEN
                RAISE EXCEPTION
                    'Downgrade refused: security audit events would be lost';
            END IF;
        END;
        $$
        """
    )

    op.execute("DROP TRIGGER trg_users_revoke_demoted_admin_access ON users")
    op.execute("DROP FUNCTION revoke_demoted_admin_access()")
    op.execute(
        "DROP TRIGGER trg_security_audit_events_no_truncate ON security_audit_events"
    )
    op.execute(
        "DROP TRIGGER trg_security_audit_events_immutable ON security_audit_events"
    )
    op.execute("DROP FUNCTION prevent_security_audit_event_mutation()")

    op.drop_table("security_audit_events")
    op.drop_table("auth_attempts")
    op.drop_table("admin_enrollment_grants")
