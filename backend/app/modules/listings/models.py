import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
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


class Listing(Base):
    __tablename__ = "listings"

    __table_args__ = (
        CheckConstraint(
            "monthly_rent > 0",
            name="ck_listings_monthly_rent_positive",
        ),
        CheckConstraint(
            "size_sqm IS NULL OR size_sqm > 0",
            name="ck_listings_size_sqm_positive",
        ),
        CheckConstraint(
            "seating_capacity IS NULL OR seating_capacity > 0",
            name="ck_listings_seating_capacity_positive",
        ),
        CheckConstraint(
            """
            lifecycle_status IN (
                'draft',
                'pending_review',
                'rejected',
                'approved_unpaid',
                'published',
                'expired',
                'archived'
            )
            """,
            name="ck_listings_valid_lifecycle_status",
        ),
        CheckConstraint(
            "availability_status IN ('available', 'rented', 'unavailable')",
            name="ck_listings_valid_availability_status",
        ),
        Index("ix_listings_lifecycle_status", "lifecycle_status"),
        Index("ix_listings_availability_status", "availability_status"),
        Index("ix_listings_area_id", "area_id"),
        Index("ix_listings_property_type_id", "property_type_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    property_type_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("property_types.id", ondelete="RESTRICT"),
        nullable=False,
    )

    area_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("areas.id", ondelete="RESTRICT"),
        nullable=False,
    )

    monthly_rent: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
    )

    size_sqm: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 2),
        nullable=True,
    )

    seating_capacity: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    description: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    location_detail: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    lifecycle_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="draft",
        server_default=text("'draft'"),
    )

    availability_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="available",
        server_default=text("'available'"),
    )

    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    hold_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    rented_at: Mapped[datetime | None] = mapped_column(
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


class ListingPhoto(Base):
    __tablename__ = "listing_photos"

    __table_args__ = (
        UniqueConstraint(
            "listing_id",
            "position",
            name="uq_listing_photos_listing_position",
        ),
        CheckConstraint(
            "position >= 0",
            name="ck_listing_photos_position_nonnegative",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    listing_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("listings.id", ondelete="CASCADE"),
        nullable=False,
    )

    storage_key: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
    )

    position: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class ListingReview(Base):
    __tablename__ = "listing_reviews"

    __table_args__ = (
        CheckConstraint(
            "decision IN ('approved', 'rejected')",
            name="ck_listing_reviews_valid_decision",
        ),
        CheckConstraint(
            """
            (decision = 'approved' AND reason IS NULL)
            OR (
                decision = 'rejected'
                AND reason IS NOT NULL
                AND length(trim(reason)) > 0
                AND length(reason) <= 1000
            )
            """,
            name="ck_listing_reviews_reason_matches_decision",
        ),
        Index(
            "ix_listing_reviews_listing_created_at",
            "listing_id",
            "created_at",
        ),
        Index("ix_listing_reviews_admin_id", "admin_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    listing_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("listings.id", ondelete="RESTRICT"),
        nullable=False,
    )

    admin_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    decision: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
    )

    reason: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
