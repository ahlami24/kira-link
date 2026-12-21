import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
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


class Town(Base):
    __tablename__ = "towns"

    __table_args__ = (
        UniqueConstraint("slug", name="uq_towns_slug"),
        CheckConstraint(
            "primary_language IN ('om', 'am', 'en')",
            name="ck_towns_primary_language_valid",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    slug: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    primary_language: Mapped[str] = mapped_column(
        String(2),
        nullable=False,
        default="om",
        server_default=text("'om'"),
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

    translations: Mapped[list["TownTranslation"]] = relationship(
        back_populates="town",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    neighborhoods: Mapped[list["Neighborhood"]] = relationship(
        back_populates="town",
    )


class TownTranslation(Base):
    __tablename__ = "town_translations"

    __table_args__ = (
        UniqueConstraint(
            "town_id",
            "locale",
            name="uq_town_translations_town_locale",
        ),
        CheckConstraint(
            "locale IN ('en', 'om', 'am')",
            name="ck_town_translations_locale",
        ),
        CheckConstraint(
            _LABEL_NOT_EMPTY_CHECK,
            name="ck_town_translations_label_not_empty",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    town_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("towns.id", ondelete="CASCADE"),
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

    town: Mapped["Town"] = relationship(
        back_populates="translations",
    )


class Neighborhood(Base):
    __tablename__ = "neighborhoods"

    __table_args__ = (
        UniqueConstraint(
            "town_id",
            "slug",
            name="uq_neighborhoods_town_slug",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    town_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("towns.id", ondelete="RESTRICT"),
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

    town: Mapped["Town"] = relationship(
        back_populates="neighborhoods",
    )

    translations: Mapped[list["NeighborhoodTranslation"]] = relationship(
        back_populates="neighborhood",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    areas: Mapped[list["Area"]] = relationship(
        back_populates="neighborhood",
    )


class NeighborhoodTranslation(Base):
    __tablename__ = "neighborhood_translations"

    __table_args__ = (
        UniqueConstraint(
            "neighborhood_id",
            "locale",
            name="uq_neighborhood_translations_neighborhood_locale",
        ),
        CheckConstraint(
            "locale IN ('en', 'om', 'am')",
            name="ck_neighborhood_translations_locale",
        ),
        CheckConstraint(
            _LABEL_NOT_EMPTY_CHECK,
            name="ck_neighborhood_translations_label_not_empty",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    neighborhood_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("neighborhoods.id", ondelete="CASCADE"),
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

    neighborhood: Mapped["Neighborhood"] = relationship(
        back_populates="translations",
    )


class Area(Base):
    __tablename__ = "areas"

    __table_args__ = (
        UniqueConstraint(
            "neighborhood_id",
            "slug",
            name="uq_areas_neighborhood_slug",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    neighborhood_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("neighborhoods.id", ondelete="RESTRICT"),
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

    neighborhood: Mapped["Neighborhood"] = relationship(
        back_populates="areas",
    )

    translations: Mapped[list["AreaTranslation"]] = relationship(
        back_populates="area",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class AreaTranslation(Base):
    __tablename__ = "area_translations"

    __table_args__ = (
        UniqueConstraint(
            "area_id",
            "locale",
            name="uq_area_translations_area_locale",
        ),
        CheckConstraint(
            "locale IN ('en', 'om', 'am')",
            name="ck_area_translations_locale",
        ),
        CheckConstraint(
            _LABEL_NOT_EMPTY_CHECK,
            name="ck_area_translations_label_not_empty",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    area_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("areas.id", ondelete="CASCADE"),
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

    area: Mapped["Area"] = relationship(
        back_populates="translations",
    )
