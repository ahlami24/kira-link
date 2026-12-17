from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.modules.catalogue.models import PropertyCategory, PropertyType
from app.modules.listings.models import Listing
from app.modules.listings.schemas import (
    ListingCreate,
    ListingLocale,
    PublicListingResponse,
)
from app.modules.locations.models import Area, Neighborhood, Town
from app.modules.users.models import User


class InvalidPropertyTypeError(Exception):
    pass


class InvalidAreaError(Exception):
    pass


class InvalidSeatingCapacityError(Exception):
    pass


class MissingTranslationError(Exception):
    pass


def resolve_translation(
    translations: list,
    requested_locale: ListingLocale,
) -> str:
    priority = list(dict.fromkeys([requested_locale, "om", "en", "am"]))

    for locale in priority:
        for translation in translations:
            if translation.locale == locale:
                return translation.label

    raise MissingTranslationError(
        f"No translation available for locale '{requested_locale}'."
    )


def create_listing(
    db: Session,
    owner_id: UUID,
    listing_data: ListingCreate,
) -> Listing:
    property_type = db.scalar(
        select(PropertyType)
        .join(PropertyCategory)
        .where(
            PropertyType.id == listing_data.property_type_id,
            PropertyType.is_active.is_(True),
            PropertyCategory.is_active.is_(True),
        )
    )

    if property_type is None:
        raise InvalidPropertyTypeError("Property type not found or inactive.")

    area = db.scalar(
        select(Area)
        .join(Neighborhood)
        .join(Town)
        .where(
            Area.id == listing_data.area_id,
            Area.is_active.is_(True),
            Neighborhood.is_active.is_(True),
            Town.is_active.is_(True),
        )
    )

    if area is None:
        raise InvalidAreaError("Area, neighborhood, or town not found or inactive.")

    if (
        property_type.category.slug != "halls"
        and listing_data.seating_capacity is not None
    ):
        raise InvalidSeatingCapacityError("Seating capacity is only allowed for halls.")

    listing = Listing(
        owner_id=owner_id,
        property_type_id=property_type.id,
        area_id=area.id,
        monthly_rent=listing_data.monthly_rent,
        size_sqm=listing_data.size_sqm,
        seating_capacity=listing_data.seating_capacity,
        description=listing_data.description,
        location_detail=listing_data.location_detail,
        lifecycle_status="pending_review",
        availability_status="available",
    )

    db.add(listing)
    db.commit()
    db.refresh(listing)

    return listing


def _public_listing_statement():
    return (
        select(
            Listing,
            PropertyType,
            PropertyCategory,
            Area,
            Neighborhood,
            Town,
        )
        .join(PropertyType, Listing.property_type_id == PropertyType.id)
        .join(PropertyCategory, PropertyType.category_id == PropertyCategory.id)
        .join(Area, Listing.area_id == Area.id)
        .join(Neighborhood, Area.neighborhood_id == Neighborhood.id)
        .join(Town, Neighborhood.town_id == Town.id)
        .join(User, Listing.owner_id == User.id)
        .options(
            selectinload(PropertyType.translations),
            selectinload(PropertyCategory.translations),
            selectinload(Area.translations),
            selectinload(Neighborhood.translations),
            selectinload(Town.translations),
        )
        .where(
            User.is_active.is_(True),
            PropertyCategory.is_active.is_(True),
            PropertyType.is_active.is_(True),
            Town.is_active.is_(True),
            Neighborhood.is_active.is_(True),
            Area.is_active.is_(True),
        )
    )


def _build_public_listing(
    row,
    locale: ListingLocale,
) -> PublicListingResponse:
    (
        listing,
        property_type,
        category,
        area,
        neighborhood,
        town,
    ) = row

    return PublicListingResponse(
        id=listing.id,
        monthly_rent=listing.monthly_rent,
        size_sqm=listing.size_sqm,
        seating_capacity=listing.seating_capacity,
        description=listing.description,
        location_detail=listing.location_detail,
        category={
            "id": category.id,
            "slug": category.slug,
            "label": resolve_translation(category.translations, locale),
        },
        property_type={
            "id": property_type.id,
            "slug": property_type.slug,
            "label": resolve_translation(property_type.translations, locale),
        },
        location={
            "town": {
                "id": town.id,
                "slug": town.slug,
                "label": resolve_translation(town.translations, locale),
            },
            "neighborhood": {
                "id": neighborhood.id,
                "slug": neighborhood.slug,
                "label": resolve_translation(neighborhood.translations, locale),
            },
            "area": {
                "id": area.id,
                "slug": area.slug,
                "label": resolve_translation(area.translations, locale),
            },
        },
        created_at=listing.created_at,
    )


def get_public_listings(
    db: Session,
    locale: ListingLocale,
) -> list[PublicListingResponse]:
    now = datetime.now(UTC)

    statement = (
        _public_listing_statement()
        .where(
            Listing.lifecycle_status == "published",
            Listing.availability_status == "available",
            or_(Listing.expires_at.is_(None), Listing.expires_at > now),
            or_(Listing.hold_expires_at.is_(None), Listing.hold_expires_at <= now),
        )
        .order_by(Listing.created_at.desc())
    )

    rows = db.execute(statement).all()

    return [_build_public_listing(row, locale) for row in rows]


def get_public_listing(
    db: Session,
    listing_id: UUID,
    locale: ListingLocale,
) -> PublicListingResponse | None:
    now = datetime.now(UTC)

    statement = _public_listing_statement().where(
        Listing.id == listing_id,
        Listing.lifecycle_status == "published",
        Listing.availability_status == "available",
        or_(Listing.expires_at.is_(None), Listing.expires_at > now),
        or_(Listing.hold_expires_at.is_(None), Listing.hold_expires_at <= now),
    )

    row = db.execute(statement).first()

    if row is None:
        return None

    return _build_public_listing(row, locale)


def get_recently_rented_listings(
    db: Session,
    locale: ListingLocale,
) -> list[PublicListingResponse]:
    now = datetime.now(UTC)
    cutoff = now - timedelta(days=settings.RECENTLY_RENTED_DISPLAY_DAYS)

    statement = (
        _public_listing_statement()
        .where(
            Listing.lifecycle_status == "published",
            Listing.availability_status == "rented",
            Listing.rented_at.is_not(None),
            Listing.rented_at >= cutoff,
            Listing.rented_at <= now,
        )
        .order_by(Listing.rented_at.desc())
    )

    rows = db.execute(statement).all()

    return [_build_public_listing(row, locale) for row in rows]
