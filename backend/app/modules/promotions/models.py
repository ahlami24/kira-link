import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class PromotionType(Base):
    __tablename__ = "promotion_types"

    __table_args__ = (
        CheckConstraint(
            "length(code) > 0 AND code = lower(code)",
            name="ck_promotion_types_code_normalized",
        ),
        CheckConstraint(
            "length(trim(display_name)) > 0",
            name="ck_promotion_types_display_name_nonempty",
        ),
        CheckConstraint(
            "display_order >= 0",
            name="ck_promotion_types_display_order_nonnegative",
        ),
        UniqueConstraint("code", name="uq_promotion_types_code"),
        Index("ix_promotion_types_display_order", "display_order"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    code: Mapped[str] = mapped_column(String(50), nullable=False)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    display_order: Mapped[int] = mapped_column(
        nullable=False,
        default=0,
        server_default=text("0"),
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


class PromotionPlan(Base):
    __tablename__ = "promotion_plans"

    __table_args__ = (
        CheckConstraint(
            "version > 0",
            name="ck_promotion_plans_version_positive",
        ),
        CheckConstraint(
            "duration_days > 0",
            name="ck_promotion_plans_duration_positive",
        ),
        CheckConstraint(
            "amount > 0",
            name="ck_promotion_plans_amount_positive",
        ),
        CheckConstraint(
            "currency = 'ETB'",
            name="ck_promotion_plans_currency_etb",
        ),
        UniqueConstraint(
            "promotion_type_id",
            "version",
            name="uq_promotion_plans_type_version",
        ),
        Index(
            "uq_promotion_plans_active_type_duration",
            "promotion_type_id",
            "duration_days",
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

    promotion_type_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("promotion_types.id", ondelete="RESTRICT"),
        nullable=False,
    )

    version: Mapped[int] = mapped_column(nullable=False)
    duration_days: Mapped[int] = mapped_column(nullable=False)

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


class ListingPromotion(Base):
    __tablename__ = "listing_promotions"

    __table_args__ = (
        CheckConstraint(
            "duration_days > 0",
            name="ck_listing_promotions_duration_positive",
        ),
        CheckConstraint(
            "expires_at > started_at",
            name="ck_listing_promotions_expiration_after_start",
        ),
        CheckConstraint(
            "status IN ('active', 'expired', 'cancelled')",
            name="ck_listing_promotions_status_valid",
        ),
        UniqueConstraint(
            "payment_order_id",
            name="uq_listing_promotions_payment_order",
        ),
        Index(
            "uq_listing_promotions_one_active_per_listing",
            "listing_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
            sqlite_where=text("status = 'active'"),
        ),
        Index(
            "ix_listing_promotions_listing_expiration",
            "listing_id",
            "expires_at",
        ),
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

    payment_order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payment_orders.id", ondelete="RESTRICT"),
        nullable=False,
    )

    promotion_type_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("promotion_types.id", ondelete="RESTRICT"),
        nullable=False,
    )

    promotion_plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("promotion_plans.id", ondelete="RESTRICT"),
        nullable=False,
    )

    plan_version: Mapped[int] = mapped_column(nullable=False)
    duration_days: Mapped[int] = mapped_column(nullable=False)

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="active",
        server_default=text("'active'"),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
