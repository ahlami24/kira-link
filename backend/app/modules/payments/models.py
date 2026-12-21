import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.modules.listings.models import Listing
    from app.modules.users.models import User


class ListingFeePlan(Base):
    __tablename__ = "listing_fee_plans"

    __table_args__ = (
        CheckConstraint(
            "version > 0",
            name="ck_listing_fee_plans_version_positive",
        ),
        CheckConstraint(
            "amount >= 0",
            name="ck_listing_fee_plans_amount_nonnegative",
        ),
        CheckConstraint(
            "validity_days > 0",
            name="ck_listing_fee_plans_validity_positive",
        ),
        Index(
            "uq_listing_fee_plans_global_type_version",
            "property_type_id",
            "version",
            unique=True,
            postgresql_where=text("town_id IS NULL"),
            sqlite_where=text("town_id IS NULL"),
        ),
        Index(
            "uq_listing_fee_plans_town_type_version",
            "property_type_id",
            "town_id",
            "version",
            unique=True,
            postgresql_where=text("town_id IS NOT NULL"),
            sqlite_where=text("town_id IS NOT NULL"),
        ),
        Index(
            "uq_listing_fee_plans_active_global_type",
            "property_type_id",
            unique=True,
            postgresql_where=text("is_active = true AND town_id IS NULL"),
            sqlite_where=text("is_active = true AND town_id IS NULL"),
        ),
        Index(
            "uq_listing_fee_plans_active_town_type",
            "property_type_id",
            "town_id",
            unique=True,
            postgresql_where=text("is_active = true AND town_id IS NOT NULL"),
            sqlite_where=text("is_active = true AND town_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    property_type_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("property_types.id", ondelete="RESTRICT"),
        nullable=False,
    )

    town_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("towns.id", ondelete="RESTRICT"),
        nullable=True,
    )

    version: Mapped[int] = mapped_column(
        nullable=False,
    )

    amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        default="ETB",
        server_default=text("'ETB'"),
    )

    validity_days: Mapped[int] = mapped_column(
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )

    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class ContactPackage(Base):
    __tablename__ = "contact_packages"

    __table_args__ = (
        CheckConstraint(
            "length(code) > 0 AND code = lower(code)",
            name="ck_contact_packages_code_normalized",
        ),
        CheckConstraint(
            "length(trim(display_name)) > 0",
            name="ck_contact_packages_display_name_nonempty",
        ),
        CheckConstraint(
            "display_order >= 0",
            name="ck_contact_packages_display_order_nonnegative",
        ),
        UniqueConstraint("code", name="uq_contact_packages_code"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    code: Mapped[str] = mapped_column(String(50), nullable=False)

    display_name: Mapped[str] = mapped_column(String(100), nullable=False)

    display_order: Mapped[int] = mapped_column(
        nullable=False,
        default=0,
        server_default=text("0"),
    )

    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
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


class ContactPackagePlan(Base):
    __tablename__ = "contact_package_plans"

    __table_args__ = (
        CheckConstraint(
            "version > 0",
            name="ck_contact_package_plans_version_positive",
        ),
        CheckConstraint(
            "amount > 0",
            name="ck_contact_package_plans_amount_positive",
        ),
        CheckConstraint(
            "contact_slots > 0",
            name="ck_contact_package_plans_slots_positive",
        ),
        CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_contact_package_plans_currency_valid",
        ),
        CheckConstraint(
            "currency GLOB '[A-Z][A-Z][A-Z]'",
            name="ck_contact_package_plans_currency",
        ).ddl_if(dialect="sqlite"),
        CheckConstraint(
            "currency ~ '^[A-Z]{3}$'",
            name="ck_contact_package_plans_currency",
        ).ddl_if(dialect="postgresql"),
        CheckConstraint(
            "access_duration_days > 0",
            name="ck_contact_package_plans_duration_positive",
        ),
        UniqueConstraint(
            "package_id",
            "version",
            name="uq_contact_package_plans_package_version",
        ),
        Index(
            "uq_contact_package_plans_active_package",
            "package_id",
            unique=True,
            postgresql_where=text("is_active = true"),
            sqlite_where=text("is_active = true"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    package_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("contact_packages.id", ondelete="RESTRICT"),
        nullable=False,
    )

    version: Mapped[int] = mapped_column(nullable=False)

    amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        default="ETB",
        server_default=text("'ETB'"),
    )

    contact_slots: Mapped[int] = mapped_column(nullable=False)

    access_duration_days: Mapped[int] = mapped_column(nullable=False)

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )

    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class ContactAccessFeePlan(Base):
    __tablename__ = "contact_access_fee_plans"

    __table_args__ = (
        CheckConstraint(
            "version > 0",
            name="ck_contact_access_fee_plans_version_positive",
        ),
        CheckConstraint(
            "amount > 0",
            name="ck_contact_access_fee_plans_amount_positive",
        ),
        CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_contact_access_fee_plans_currency_valid",
        ),
        CheckConstraint(
            "currency GLOB '[A-Z][A-Z][A-Z]'",
            name="ck_contact_access_fee_plans_currency",
        ).ddl_if(dialect="sqlite"),
        CheckConstraint(
            "currency ~ '^[A-Z]{3}$'",
            name="ck_contact_access_fee_plans_currency",
        ).ddl_if(dialect="postgresql"),
        UniqueConstraint("version", name="uq_contact_access_fee_plans_version"),
        Index(
            "uq_contact_access_fee_plans_active",
            "is_active",
            unique=True,
            postgresql_where=text("is_active = true"),
            sqlite_where=text("is_active = true"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    version: Mapped[int] = mapped_column(nullable=False)

    amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        default="ETB",
        server_default=text("'ETB'"),
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )

    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class PaymentOrder(Base):
    __tablename__ = "payment_orders"

    __table_args__ = (
        CheckConstraint(
            "purchase_type IN ('listing_publication', 'listing_contact_access')",
            name="ck_payment_orders_purchase_type_valid",
        ),
        CheckConstraint(
            "("
            "purchase_type = 'listing_publication' "
            "AND fee_plan_id IS NOT NULL "
            "AND contact_access_fee_plan_id IS NULL "
            "AND validity_days IS NOT NULL "
            "AND validity_days > 0 "
            "AND access_duration_days IS NULL"
            ") OR ("
            "purchase_type = 'listing_contact_access' "
            "AND fee_plan_id IS NULL "
            "AND contact_access_fee_plan_id IS NOT NULL "
            "AND validity_days IS NULL "
            "AND access_duration_days IS NOT NULL "
            "AND access_duration_days > 0 "
            "AND access_duration_days = 5"
            ")",
            name="ck_payment_orders_purchase_references_valid",
        ),
        CheckConstraint(
            "plan_version > 0",
            name="ck_payment_orders_plan_version_positive",
        ),
        CheckConstraint(
            "amount > 0",
            name="ck_payment_orders_amount_positive",
        ),
        CheckConstraint(
            "validity_days > 0",
            name="ck_payment_orders_validity_positive",
        ),
        CheckConstraint(
            "status IN ("
            "'awaiting_payment', "
            "'payment_submitted', "
            "'paid', "
            "'cancelled', "
            "'expired', "
            "'refunded'"
            ")",
            name="ck_payment_orders_status_valid",
        ),
        Index("ix_payment_orders_listing_id", "listing_id"),
        Index("ix_payment_orders_user_id", "user_id"),
        Index("ix_payment_orders_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    listing_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("listings.id", ondelete="RESTRICT"),
        nullable=False,
    )

    purchase_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="listing_publication",
        server_default=text("'listing_publication'"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    fee_plan_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("listing_fee_plans.id", ondelete="RESTRICT"),
        nullable=True,
    )

    contact_access_fee_plan_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contact_access_fee_plans.id", ondelete="RESTRICT"),
        nullable=True,
    )

    plan_version: Mapped[int] = mapped_column(nullable=False)

    amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
    )

    validity_days: Mapped[int | None] = mapped_column(nullable=True)

    access_duration_days: Mapped[int | None] = mapped_column(nullable=True)

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="awaiting_payment",
        server_default=text("'awaiting_payment'"),
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class ContactAccess(Base):
    __tablename__ = "contact_access"

    __table_args__ = (
        CheckConstraint(
            "expires_at > granted_at",
            name="ck_contact_access_expiration_after_grant",
        ),
        UniqueConstraint(
            "payment_order_id",
            name="uq_contact_access_payment_order",
        ),
        Index(
            "ix_contact_access_user_listing_expires",
            "user_id",
            "listing_id",
            "expires_at",
        ),
        Index("ix_contact_access_listing_id", "listing_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    listing_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("listings.id", ondelete="RESTRICT"),
        nullable=False,
    )

    payment_order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payment_orders.id", ondelete="RESTRICT"),
        nullable=False,
    )

    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    user: Mapped["User"] = relationship("User")
    listing: Mapped["Listing"] = relationship("Listing")
    payment_order: Mapped["PaymentOrder"] = relationship("PaymentOrder")


class PaymentMethod(Base):
    __tablename__ = "payment_methods"

    __table_args__ = (UniqueConstraint("code", name="uq_payment_methods_code"),)

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    code: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    instructions: Mapped[str] = mapped_column(
        String(2000),
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )

    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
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


class PaymentAttempt(Base):
    __tablename__ = "payment_attempts"

    __table_args__ = (
        CheckConstraint(
            "claimed_amount > 0",
            name="ck_payment_attempts_claimed_amount_positive",
        ),
        CheckConstraint(
            "status IN ('pending', 'confirmed', 'rejected')",
            name="ck_payment_attempts_status_valid",
        ),
        Index(
            "uq_payment_attempts_active_reference",
            "payment_method_id",
            "normalized_reference",
            unique=True,
            postgresql_where=text("status != 'rejected'"),
            sqlite_where=text("status != 'rejected'"),
        ),
        Index("ix_payment_attempts_payment_order_id", "payment_order_id"),
        Index("ix_payment_attempts_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    payment_order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payment_orders.id", ondelete="RESTRICT"),
        nullable=False,
    )

    payment_method_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payment_methods.id", ondelete="RESTRICT"),
        nullable=False,
    )

    transaction_reference: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    normalized_reference: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    claimed_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
    )

    payer_name: Mapped[str | None] = mapped_column(
        String(150),
        nullable=True,
    )

    payer_phone: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    evidence_storage_key: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )

    verified_amount: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2),
        nullable=True,
    )

    verified_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )

    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    rejection_reason: Mapped[str | None] = mapped_column(
        String(1000),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class PaymentConfig(Base):
    __tablename__ = "payment_configs"

    __table_args__ = (
        CheckConstraint(
            "id = 1",
            name="ck_payment_configs_singleton",
        ),
        CheckConstraint(
            "payment_window_hours > 0",
            name="ck_payment_configs_window_positive",
        ),
        CheckConstraint(
            "max_payment_attempts > 0",
            name="ck_payment_configs_attempts_positive",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    payment_window_hours: Mapped[int] = mapped_column(
        nullable=False,
        default=24,
        server_default=text("24"),
    )

    max_payment_attempts: Mapped[int] = mapped_column(
        nullable=False,
        default=3,
        server_default=text("3"),
    )

    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class PaymentConfigAudit(Base):
    __tablename__ = "payment_config_audits"

    __table_args__ = (
        CheckConstraint(
            "payment_window_hours_before > 0 AND payment_window_hours_after > 0",
            name="ck_payment_config_audits_window_positive",
        ),
        CheckConstraint(
            "max_payment_attempts_before > 0 AND max_payment_attempts_after > 0",
            name="ck_payment_config_audits_attempts_positive",
        ),
        Index("ix_payment_config_audits_changed_at", "changed_at"),
        Index("ix_payment_config_audits_changed_by", "changed_by"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    payment_window_hours_before: Mapped[int] = mapped_column(
        nullable=False,
    )

    payment_window_hours_after: Mapped[int] = mapped_column(
        nullable=False,
    )

    max_payment_attempts_before: Mapped[int] = mapped_column(
        nullable=False,
    )

    max_payment_attempts_after: Mapped[int] = mapped_column(
        nullable=False,
    )

    reason: Mapped[str] = mapped_column(
        String(1000),
        nullable=False,
    )

    changed_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class PaymentDecisionAudit(Base):
    __tablename__ = "payment_decision_audits"

    __table_args__ = (
        CheckConstraint(
            "decision IN ('confirmed', 'rejected')",
            name="ck_payment_decision_audits_decision_valid",
        ),
        CheckConstraint(
            "attempt_status_before = 'pending'",
            name="ck_payment_decision_audits_attempt_before_valid",
        ),
        CheckConstraint(
            "attempt_status_after = decision",
            name="ck_payment_decision_audits_attempt_after_valid",
        ),
        CheckConstraint(
            "order_status_before = 'payment_submitted'",
            name="ck_payment_decision_audits_order_before_valid",
        ),
        CheckConstraint(
            "(decision = 'confirmed' AND order_status_after = 'paid') OR "
            "(decision = 'rejected' AND "
            "order_status_after IN ('awaiting_payment', 'expired'))",
            name="ck_payment_decision_audits_order_after_valid",
        ),
        CheckConstraint(
            "verified_amount IS NULL OR verified_amount > 0",
            name="ck_payment_decision_audits_verified_amount_positive",
        ),
        CheckConstraint(
            "decision != 'confirmed' OR verified_amount IS NOT NULL",
            name="ck_payment_decision_audits_confirmed_amount_required",
        ),
        CheckConstraint(
            "decision != 'rejected' OR verified_amount IS NULL",
            name="ck_payment_decision_audits_rejection_amount_null",
        ),
        CheckConstraint(
            "decision != 'rejected' OR "
            "(reason IS NOT NULL AND length(trim(reason)) > 0)",
            name="ck_payment_decision_audits_rejection_reason_required",
        ),
        CheckConstraint(
            "amount_mismatch_override = false OR ("
            "decision = 'confirmed' AND reason IS NOT NULL "
            "AND length(trim(reason)) > 0"
            ")",
            name="ck_payment_decision_audits_override_reason_required",
        ),
        UniqueConstraint(
            "payment_attempt_id",
            name="uq_payment_decision_audits_attempt",
        ),
        Index(
            "ix_payment_decision_audits_payment_order_id",
            "payment_order_id",
        ),
        Index(
            "ix_payment_decision_audits_admin_id",
            "admin_id",
        ),
        Index(
            "ix_payment_decision_audits_created_at",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    payment_attempt_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payment_attempts.id", ondelete="RESTRICT"),
        nullable=False,
    )

    payment_order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payment_orders.id", ondelete="RESTRICT"),
        nullable=False,
    )

    admin_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    decision: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    attempt_status_before: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    attempt_status_after: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    order_status_before: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    order_status_after: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    verified_amount: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2),
        nullable=True,
    )

    amount_mismatch_override: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )

    reason: Mapped[str | None] = mapped_column(
        String(1000),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
