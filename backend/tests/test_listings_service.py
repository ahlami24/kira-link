import uuid
from decimal import Decimal

import pytest

from app.modules.catalogue.models import PropertyCategory, PropertyType
from app.modules.listings.schemas import ListingCreate
from app.modules.listings.service import (
    InvalidAreaError,
    InvalidPropertyTypeError,
    InvalidSeatingCapacityError,
    create_listing,
)
from app.modules.locations.models import Area, Neighborhood, Town
from app.modules.users.models import User


def create_listing_dependencies(
    db_session,
    category_slug="residential",
    category_active=True,
    property_type_active=True,
    town_active=True,
    neighborhood_active=True,
    area_active=True,
):
    user = User(
        full_name="Test Owner",
        phone_number="+251911000001",
        password_hash="test-password-hash",
    )

    category = PropertyCategory(
        slug=category_slug,
        is_active=category_active,
    )

    town = Town(
        slug="shashamane",
        is_active=town_active,
    )

    db_session.add_all([user, category, town])
    db_session.flush()

    property_type = PropertyType(
        category_id=category.id,
        slug="test-property",
        is_active=property_type_active,
    )

    neighborhood = Neighborhood(
        town_id=town.id,
        slug="abosto",
        is_active=neighborhood_active,
    )

    db_session.add_all([property_type, neighborhood])
    db_session.flush()

    area = Area(
        neighborhood_id=neighborhood.id,
        slug="area-01",
        is_active=area_active,
    )

    db_session.add(area)
    db_session.flush()

    return user, property_type, area


def create_listing_data(property_type, area, **overrides):
    data = {
        "property_type_id": property_type.id,
        "area_id": area.id,
        "monthly_rent": Decimal("15000.00"),
        "description": "Spacious property.",
    }

    data.update(overrides)

    return ListingCreate(**data)


def test_create_listing_successfully(db_session):
    user, property_type, area = create_listing_dependencies(db_session)

    listing = create_listing(
        db_session,
        user.id,
        create_listing_data(property_type, area),
    )

    assert listing.id is not None
    assert listing.owner_id == user.id
    assert listing.property_type_id == property_type.id
    assert listing.area_id == area.id
    assert listing.monthly_rent == Decimal("15000.00")
    assert listing.lifecycle_status == "pending_review"
    assert listing.availability_status == "available"


def test_create_listing_with_optional_fields(db_session):
    user, property_type, area = create_listing_dependencies(db_session)

    listing = create_listing(
        db_session,
        user.id,
        create_listing_data(
            property_type,
            area,
            size_sqm=Decimal("120.50"),
            location_detail="Near the main road",
        ),
    )

    assert listing.size_sqm == Decimal("120.50")
    assert listing.location_detail == "Near the main road"
    assert listing.seating_capacity is None


def test_create_listing_with_halls_seating_capacity(db_session):
    user, property_type, area = create_listing_dependencies(
        db_session,
        category_slug="halls",
    )

    listing = create_listing(
        db_session,
        user.id,
        create_listing_data(
            property_type,
            area,
            seating_capacity=200,
        ),
    )

    assert listing.seating_capacity == 200
    assert listing.lifecycle_status == "pending_review"
    assert listing.availability_status == "available"


@pytest.mark.parametrize("category_slug", ["residential", "commercial"])
def test_create_non_halls_listing_rejects_seating_capacity(
    db_session,
    category_slug,
):
    user, property_type, area = create_listing_dependencies(
        db_session,
        category_slug=category_slug,
    )

    with pytest.raises(InvalidSeatingCapacityError):
        create_listing(
            db_session,
            user.id,
            create_listing_data(
                property_type,
                area,
                seating_capacity=100,
            ),
        )


def test_create_listing_rejects_inactive_property_type(db_session):
    user, property_type, area = create_listing_dependencies(
        db_session,
        property_type_active=False,
    )

    with pytest.raises(InvalidPropertyTypeError):
        create_listing(
            db_session,
            user.id,
            create_listing_data(property_type, area),
        )


def test_create_listing_rejects_inactive_category(db_session):
    user, property_type, area = create_listing_dependencies(
        db_session,
        category_active=False,
    )

    with pytest.raises(InvalidPropertyTypeError):
        create_listing(
            db_session,
            user.id,
            create_listing_data(property_type, area),
        )


def test_create_listing_rejects_inactive_area(db_session):
    user, property_type, area = create_listing_dependencies(
        db_session,
        area_active=False,
    )

    with pytest.raises(InvalidAreaError):
        create_listing(
            db_session,
            user.id,
            create_listing_data(property_type, area),
        )


def test_create_listing_rejects_inactive_neighborhood(db_session):
    user, property_type, area = create_listing_dependencies(
        db_session,
        neighborhood_active=False,
    )

    with pytest.raises(InvalidAreaError):
        create_listing(
            db_session,
            user.id,
            create_listing_data(property_type, area),
        )


def test_create_listing_rejects_inactive_town(db_session):
    user, property_type, area = create_listing_dependencies(
        db_session,
        town_active=False,
    )

    with pytest.raises(InvalidAreaError):
        create_listing(
            db_session,
            user.id,
            create_listing_data(property_type, area),
        )


def test_create_listing_rejects_nonexistent_property_type(db_session):
    user, _, area = create_listing_dependencies(db_session)

    data = ListingCreate(
        property_type_id=uuid.uuid4(),
        area_id=area.id,
        monthly_rent=Decimal("15000.00"),
        description="Spacious property.",
    )

    with pytest.raises(InvalidPropertyTypeError):
        create_listing(db_session, user.id, data)


def test_create_listing_rejects_nonexistent_area(db_session):
    user, property_type, _ = create_listing_dependencies(db_session)

    data = ListingCreate(
        property_type_id=property_type.id,
        area_id=uuid.uuid4(),
        monthly_rent=Decimal("15000.00"),
        description="Spacious property.",
    )

    with pytest.raises(InvalidAreaError):
        create_listing(db_session, user.id, data)
