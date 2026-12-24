import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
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
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Listing(Base):
    __tablename__ = "listings"

    __table_args__ = (
        CheckConstraint(
            "length(trim(title)) > 0",
            name="ck_listings_title_nonempty",
        ),
        CheckConstraint(
            "description_locale IN ('om', 'am', 'en')",
            name="ck_listings_description_locale_valid",
        ),
        CheckConstraint(
            "rent_amount > 0",
            name="ck_listings_rent_amount_positive",
        ),
        CheckConstraint(
            "rent_period IN ('hourly', 'daily', 'weekly', 'monthly', 'yearly')",
            name="ck_listings_rent_period_valid",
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
            "content_version > 0",
            name="ck_listings_content_version_positive",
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

    title: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        default="Untitled listing",
        server_default=text("'Untitled listing'"),
    )

    description_locale: Mapped[str] = mapped_column(
        String(2),
        nullable=False,
        default="om",
        server_default=text("'om'"),
    )

    rent_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
    )

    rent_period: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
        default="monthly",
        server_default=text("'monthly'"),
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

    dynamic_fields: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )

    content_version: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=1,
        server_default=text("1"),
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


_legacy_snapshot_fields = (
    "property_type_id",
    "area_id",
    "monthly_rent",
    "size_sqm",
    "seating_capacity",
    "description",
    "location_detail",
)

_current_snapshot_fields = (
    "property_type_id",
    "area_id",
    "title",
    "description_locale",
    "rent_amount",
    "rent_period",
    "size_sqm",
    "seating_capacity",
    "description",
    "location_detail",
)


def _snapshot_check(
    column: str,
    fields: tuple[str, ...],
    required_text_fields: tuple[str, ...],
    *,
    dialect: str,
) -> str:
    if dialect == "sqlite":
        checks = [
            f"json_type({column}) = 'object'",
            *(f"json_type({column}, '$.{field}') IS NOT NULL" for field in fields),
            *(
                f"json_type({column}, '$.{field}') = 'text'"
                for field in required_text_fields
            ),
            *(
                f"json_type({column}, '$.{field}') IN ('text', 'null')"
                for field in ("size_sqm", "location_detail")
            ),
            f"json_type({column}, '$.seating_capacity') IN ('integer', 'null')",
        ]
    else:
        fields_sql = ", ".join(f"'{field}'" for field in fields)
        checks = [
            f"jsonb_typeof({column}) = 'object'",
            f"{column} ?& ARRAY[{fields_sql}]",
            *(
                f"jsonb_typeof({column}->'{field}') = 'string'"
                for field in required_text_fields
            ),
            *(
                f"jsonb_typeof({column}->'{field}') IN ('string', 'null')"
                for field in ("size_sqm", "location_detail")
            ),
            f"jsonb_typeof({column}->'seating_capacity') IN ('number', 'null')",
        ]

    return " AND ".join(checks)


def _revision_snapshot_check(column: str, *, dialect: str) -> str:
    legacy = _snapshot_check(
        column,
        _legacy_snapshot_fields,
        ("property_type_id", "area_id", "monthly_rent", "description"),
        dialect=dialect,
    )
    current = _snapshot_check(
        column,
        _current_snapshot_fields,
        (
            "property_type_id",
            "area_id",
            "title",
            "description_locale",
            "rent_amount",
            "rent_period",
            "description",
        ),
        dialect=dialect,
    )
    if dialect == "sqlite":
        dynamic_fields_check = (
            f"(json_type({column}, '$.dynamic_fields') IS NULL "
            f"OR json_type({column}, '$.dynamic_fields') = 'object')"
        )
    else:
        dynamic_fields_check = (
            f"(NOT ({column} ? 'dynamic_fields') "
            f"OR jsonb_typeof({column}->'dynamic_fields') = 'object')"
        )

    return f"(({legacy}) OR ({current})) AND {dynamic_fields_check}"


class ListingRevision(Base):
    __tablename__ = "listing_revisions"

    __table_args__ = (
        CheckConstraint(
            "revision_number > 0",
            name="ck_listing_revisions_revision_number_positive",
        ),
        CheckConstraint(
            "status IN ('draft', 'pending_review', 'rejected', 'stale', 'applied')",
            name="ck_listing_revisions_valid_status",
        ),
        CheckConstraint(
            "base_listing_version > 0",
            name="ck_listing_revisions_base_version_positive",
        ),
        CheckConstraint(
            "snapshot_schema_version > 0",
            name="ck_listing_revisions_schema_version_positive",
        ),
        CheckConstraint(
            _revision_snapshot_check("base_snapshot", dialect="sqlite"),
            name="ck_listing_revisions_base_snapshot_fields",
        ).ddl_if(dialect="sqlite"),
        CheckConstraint(
            _revision_snapshot_check("proposed_snapshot", dialect="sqlite"),
            name="ck_listing_revisions_proposed_snapshot_fields",
        ).ddl_if(dialect="sqlite"),
        CheckConstraint(
            _revision_snapshot_check("base_snapshot", dialect="postgresql"),
            name="ck_listing_revisions_base_snapshot_fields",
        ).ddl_if(dialect="postgresql"),
        CheckConstraint(
            _revision_snapshot_check("proposed_snapshot", dialect="postgresql"),
            name="ck_listing_revisions_proposed_snapshot_fields",
        ).ddl_if(dialect="postgresql"),
        UniqueConstraint(
            "listing_id",
            "revision_number",
            name="uq_listing_revisions_listing_revision_number",
        ),
        UniqueConstraint(
            "id",
            "listing_id",
            name="uq_listing_revisions_id_listing",
        ),
        ForeignKeyConstraint(
            ["supersedes_revision_id", "listing_id"],
            ["listing_revisions.id", "listing_revisions.listing_id"],
            ondelete="RESTRICT",
            name="fk_listing_revisions_supersedes_same_listing",
        ),
        Index(
            "uq_listing_revisions_one_active_per_listing",
            "listing_id",
            unique=True,
            postgresql_where=text("status IN ('draft', 'pending_review')"),
            sqlite_where=text("status IN ('draft', 'pending_review')"),
        ),
        Index(
            "ix_listing_revisions_pending_queue",
            "status",
            "submitted_at",
            "id",
        ),
        Index(
            "ix_listing_revisions_owner_history",
            "listing_id",
            "revision_number",
        ),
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

    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)

    created_by_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    supersedes_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
    )

    status: Mapped[str] = mapped_column(String(20), nullable=False)

    base_listing_version: Mapped[int] = mapped_column(BigInteger, nullable=False)

    snapshot_schema_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=2,
        server_default=text("2"),
    )

    base_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
    )

    proposed_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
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

    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    stale_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    stale_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class ListingRevisionReview(Base):
    __tablename__ = "listing_revision_reviews"

    __table_args__ = (
        CheckConstraint(
            "decision IN ('approved', 'rejected')",
            name="ck_listing_revision_reviews_valid_decision",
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
            name="ck_listing_revision_reviews_reason_matches_decision",
        ),
        UniqueConstraint(
            "revision_id",
            name="uq_listing_revision_reviews_revision_id",
        ),
        Index("ix_listing_revision_reviews_admin_id", "admin_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    revision_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("listing_revisions.id", ondelete="RESTRICT"),
        nullable=False,
    )

    admin_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    decision: Mapped[str] = mapped_column(String(10), nullable=False)

    reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class ListingPhotoConfig(Base):
    __tablename__ = "listing_photo_configs"

    __table_args__ = (
        CheckConstraint("id = 1", name="ck_listing_photo_configs_singleton"),
        CheckConstraint(
            "max_photos > 0",
            name="ck_listing_photo_configs_max_photos_positive",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    max_photos: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=5,
        server_default=text("5"),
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


class ListingPhotoConfigAudit(Base):
    __tablename__ = "listing_photo_config_audits"

    __table_args__ = (
        CheckConstraint(
            "max_photos_before > 0 AND max_photos_after > 0",
            name="ck_listing_photo_config_audits_max_photos_positive",
        ),
        Index("ix_listing_photo_config_audits_changed_at", "changed_at"),
        Index("ix_listing_photo_config_audits_changed_by", "changed_by"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    max_photos_before: Mapped[int] = mapped_column(Integer, nullable=False)
    max_photos_after: Mapped[int] = mapped_column(Integer, nullable=False)

    reason: Mapped[str] = mapped_column(String(1000), nullable=False)

    changed_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
