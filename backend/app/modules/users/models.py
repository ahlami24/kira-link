import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class User(Base):
    __tablename__ = "users"

    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'suspended', 'deleted')",
            name="ck_users_status_valid",
        ),
        CheckConstraint(
            "(totp_pending_secret_encrypted IS NULL) = "
            "(totp_pending_secret_created_at IS NULL)",
            name="ck_users_totp_pending_pair",
        ),
        CheckConstraint(
            "(totp_secret_encrypted IS NULL AND totp_enabled_at IS NULL "
            "AND totp_last_counter IS NULL) OR "
            "(totp_secret_encrypted IS NOT NULL AND totp_enabled_at IS NOT NULL "
            "AND totp_last_counter IS NOT NULL)",
            name="ck_users_totp_active_pair",
        ),
        UniqueConstraint("phone_number", name="uq_users_phone_number"),
        UniqueConstraint("email", name="uq_users_email"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    full_name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    phone_number: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    email: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    password_hash: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="active",
        server_default=text("'active'"),
    )

    @property
    def is_active(self) -> bool:
        """Compatibility property; account state is stored in status."""
        return self.status == "active"

    @is_active.setter
    def is_active(self, value: bool) -> None:
        self.status = "active" if value else "suspended"

    is_admin: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )

    totp_pending_secret_encrypted: Mapped[str | None] = mapped_column(
        String(512), nullable=True
    )

    totp_pending_secret_created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    totp_secret_encrypted: Mapped[str | None] = mapped_column(
        String(512), nullable=True
    )

    totp_enabled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    totp_last_counter: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    phone_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    __table_args__ = (
        Index("ix_auth_sessions_user_id", "user_id"),
        Index("ix_auth_sessions_expires_at", "expires_at"),
        UniqueConstraint(
            "replaced_by_session_id",
            name="uq_auth_sessions_replaced_by_session_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    admin_mfa_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    revoke_reason: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    replaced_by_session_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "auth_sessions.id",
            name="fk_auth_sessions_replaced_by_session_id",
            ondelete="SET NULL",
        ),
        nullable=True,
    )


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_refresh_tokens_token_hash"),
        Index("ix_refresh_tokens_session_id", "session_id"),
        Index("ix_refresh_tokens_expires_at", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("auth_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )

    token_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


class AccountStatusAudit(Base):
    __tablename__ = "account_status_audits"

    __table_args__ = (
        CheckConstraint(
            "previous_status IN ('active', 'suspended', 'deleted')",
            name="ck_account_status_audits_previous_status",
        ),
        CheckConstraint(
            "new_status IN ('active', 'suspended', 'deleted')",
            name="ck_account_status_audits_new_status",
        ),
        CheckConstraint(
            "previous_status != new_status",
            name="ck_account_status_audits_status_changed",
        ),
        CheckConstraint(
            "length(trim(reason)) > 0",
            name="ck_account_status_audits_reason_not_empty",
        ),
        Index(
            "ix_account_status_audits_target_created",
            "target_user_id",
            "created_at",
        ),
        Index(
            "ix_account_status_audits_actor_created",
            "actor_user_id",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    target_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    actor_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    previous_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    new_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    reason: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


_LIVE_GRANT = text("consumed_at IS NULL AND revoked_at IS NULL")


class AdminEnrollmentGrant(Base):
    """One-time permission for an administrator to enroll an authenticator.

    "Live" means neither consumed nor revoked. An expired grant is still live
    for the unique index, so issuing a grant must first revoke the previous one.
    """

    __tablename__ = "admin_enrollment_grants"

    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_admin_enrollment_grants_token_hash"),
        CheckConstraint(
            "length(token_hash) = 64",
            name="ck_admin_enrollment_grants_token_hash_length",
        ),
        CheckConstraint(
            "expires_at > issued_at",
            name="ck_admin_enrollment_grants_expiry",
        ),
        CheckConstraint(
            "consumed_at IS NULL OR revoked_at IS NULL",
            name="ck_admin_enrollment_grants_single_end_state",
        ),
        CheckConstraint(
            "length(trim(operator_identifier)) > 0",
            name="ck_admin_enrollment_grants_operator_not_empty",
        ),
        Index(
            "uq_admin_enrollment_grants_live_user",
            "user_id",
            unique=True,
            postgresql_where=_LIVE_GRANT,
            sqlite_where=_LIVE_GRANT,
        ),
        Index("ix_admin_enrollment_grants_user_issued", "user_id", "issued_at"),
        Index("ix_admin_enrollment_grants_session_id", "started_session_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    started_session_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("auth_sessions.id", ondelete="SET NULL"),
        nullable=True,
    )

    operator_identifier: Mapped[str] = mapped_column(String(150), nullable=False)


class AuthAttempt(Base):
    """Authentication attempt used for rolling-window rate limits.

    There is deliberately no foreign key to users: unknown accounts are counted
    too, and inserting an attempt must never wait on a locked user row.
    """

    __tablename__ = "auth_attempts"

    __table_args__ = (
        CheckConstraint(
            "bucket_type IN ('totp_account', 'password_account', "
            "'password_source', 'password_account_source')",
            name="ck_auth_attempts_bucket_type",
        ),
        CheckConstraint(
            "length(bucket_key_hash) = 64",
            name="ck_auth_attempts_bucket_key_hash_length",
        ),
        CheckConstraint(
            "outcome IN ('pending', 'success', 'failure')",
            name="ck_auth_attempts_outcome",
        ),
        Index(
            "ix_auth_attempts_bucket_time",
            "bucket_type",
            "bucket_key_hash",
            "attempted_at",
        ),
        Index("ix_auth_attempts_attempted_at", "attempted_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    bucket_type: Mapped[str] = mapped_column(String(30), nullable=False)

    bucket_key_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    attempted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    outcome: Mapped[str] = mapped_column(String(10), nullable=False)


class SecurityAuditEvent(Base):
    """Security event. Never store secrets, codes or tokens in any column.

    PostgreSQL triggers (created by migration) reject UPDATE, DELETE and
    TRUNCATE. They do not stop a table owner or superuser.
    """

    __tablename__ = "security_audit_events"

    __table_args__ = (
        CheckConstraint(
            "length(trim(action)) > 0",
            name="ck_security_audit_events_action_not_empty",
        ),
        CheckConstraint(
            "length(trim(target_identifier)) > 0",
            name="ck_security_audit_events_target_not_empty",
        ),
        CheckConstraint(
            "length(trim(actor_identifier)) > 0",
            name="ck_security_audit_events_actor_not_empty",
        ),
        Index(
            "ix_security_audit_events_target_time",
            "target_identifier",
            "occurred_at",
        ),
        Index("ix_security_audit_events_occurred_at", "occurred_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    action: Mapped[str] = mapped_column(String(50), nullable=False)

    target_identifier: Mapped[str] = mapped_column(String(64), nullable=False)

    actor_identifier: Mapped[str] = mapped_column(String(150), nullable=False)

    details: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )
