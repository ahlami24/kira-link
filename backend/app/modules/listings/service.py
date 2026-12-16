from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.catalogue.models import PropertyCategory, PropertyType
from app.modules.listings.models import Listing
from app.modules.listings.schemas import ListingCreate
from app.modules.locations.models import Area, Neighborhood, Town


class InvalidPropertyTypeError(Exception):
    pass


class InvalidAreaError(Exception):
    pass


class InvalidSeatingCapacityError(Exception):
    pass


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
