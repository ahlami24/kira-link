import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

_LABEL_NOT_EMPTY_CHECK = (
    "length(replace(replace(replace(replace(label, ' ', ''), "
    f"'{chr(9)}', ''), '{chr(10)}', ''), '{chr(13)}', '')) > 0"
)


class PropertyCategory(Base):
    __tablename__ = "property_categories"

    __table_args__ = (UniqueConstraint("slug", name="uq_property_categories_slug"),)

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    slug: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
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

    property_types: Mapped[list["PropertyType"]] = relationship(
        back_populates="category",
    )

    translations: Mapped[list["CategoryTranslation"]] = relationship(
        back_populates="category",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class CategoryTranslation(Base):
    __tablename__ = "category_translations"

    __table_args__ = (
        UniqueConstraint(
            "category_id",
            "locale",
            name="uq_category_translations_category_locale",
        ),
        CheckConstraint(
            "locale IN ('en', 'om', 'am')",
            name="ck_category_translations_locale",
        ),
        CheckConstraint(
            _LABEL_NOT_EMPTY_CHECK,
            name="ck_category_translations_label_not_empty",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    category_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("property_categories.id", ondelete="CASCADE"),
        nullable=False,
    )

    locale: Mapped[str] = mapped_column(
        String(2),
        nullable=False,
    )

    label: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    category: Mapped["PropertyCategory"] = relationship(
        back_populates="translations",
    )


class PropertyType(Base):
    __tablename__ = "property_types"

    __table_args__ = (
        UniqueConstraint(
            "category_id",
            "slug",
            name="uq_property_types_category_slug",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    category_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("property_categories.id", ondelete="RESTRICT"),
        nullable=False,
    )

    slug: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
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

    category: Mapped["PropertyCategory"] = relationship(
        back_populates="property_types",
    )

    translations: Mapped[list["PropertyTypeTranslation"]] = relationship(
        back_populates="property_type",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    rental_periods: Mapped[list["PropertyTypeRentalPeriod"]] = relationship(
        back_populates="property_type",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class PropertyTypeTranslation(Base):
    __tablename__ = "property_type_translations"

    __table_args__ = (
        UniqueConstraint(
            "property_type_id",
            "locale",
            name="uq_property_type_translations_type_locale",
        ),
        CheckConstraint(
            "locale IN ('en', 'om', 'am')",
            name="ck_property_type_translations_locale",
        ),
        CheckConstraint(
            _LABEL_NOT_EMPTY_CHECK,
            name="ck_property_type_translations_label_not_empty",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    property_type_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("property_types.id", ondelete="CASCADE"),
        nullable=False,
    )

    locale: Mapped[str] = mapped_column(
        String(2),
        nullable=False,
    )

    label: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    property_type: Mapped["PropertyType"] = relationship(
        back_populates="translations",
    )


class PropertyTypeRentalPeriod(Base):
    __tablename__ = "property_type_rental_periods"

    __table_args__ = (
        UniqueConstraint(
            "property_type_id",
            "period",
            name="uq_property_type_rental_periods_type_period",
        ),
        CheckConstraint(
            "period IN ('hourly', 'daily', 'weekly', 'monthly', 'yearly')",
            name="ck_property_type_rental_periods_valid_period",
        ),
        CheckConstraint(
            "display_order >= 0",
            name="ck_property_type_rental_periods_display_order_nonnegative",
        ),
        Index(
            "ix_property_type_rental_periods_type_order",
            "property_type_id",
            "display_order",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    property_type_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("property_types.id", ondelete="CASCADE"),
        nullable=False,
    )

    period: Mapped[str] = mapped_column(String(10), nullable=False)

    display_order: Mapped[int] = mapped_column(
        Integer,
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

    property_type: Mapped["PropertyType"] = relationship(
        back_populates="rental_periods",
    )
