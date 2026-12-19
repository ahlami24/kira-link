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
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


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
        UniqueConstraint(
            "property_type_id",
            "version",
            name="uq_listing_fee_plans_type_version",
        ),
        Index(
            "uq_listing_fee_plans_active_type",
            "property_type_id",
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

    property_type_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("property_types.id", ondelete="RESTRICT"),
        nullable=False,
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
