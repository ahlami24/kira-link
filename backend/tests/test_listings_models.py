from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.modules.catalogue.models import PropertyCategory, PropertyType
from app.modules.listings.models import Listing, ListingPhoto, ListingReview
from app.modules.locations.models import Area, Neighborhood, Town
from app.modules.users.models import User


def create_listing_dependencies(db_session):
    user = User(
        full_name="Test Owner",
        phone_number="+251911000001",
        password_hash="test-password-hash",
    )
    category = PropertyCategory(slug="residential")
    town = Town(slug="shashamane")

    db_session.add_all([user, category, town])
    db_session.flush()

    property_type = PropertyType(
        category_id=category.id,
        slug="apartment",
    )
    neighborhood = Neighborhood(
        town_id=town.id,
        slug="center",
    )

    db_session.add_all([property_type, neighborhood])
    db_session.flush()

    area = Area(
        neighborhood_id=neighborhood.id,
        slug="main-road",
    )

    db_session.add(area)
    db_session.flush()

    return user, property_type, area


def test_listing_accepts_valid_record(db_session):
    user, property_type, area = create_listing_dependencies(db_session)

    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        monthly_rent=Decimal("15000.00"),
        description="Spacious apartment.",
    )

    db_session.add(listing)
    db_session.commit()

    assert listing.id is not None
    assert listing.lifecycle_status == "draft"
    assert listing.availability_status == "available"


@pytest.mark.parametrize("rent", [Decimal("0"), Decimal("-100")])
def test_listing_rejects_non_positive_rent(db_session, rent):
    user, property_type, area = create_listing_dependencies(db_session)

    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        monthly_rent=rent,
        description="Spacious apartment.",
    )

    db_session.add(listing)

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


@pytest.mark.parametrize("size", [Decimal("0"), Decimal("-10")])
def test_listing_rejects_non_positive_size(db_session, size):
    user, property_type, area = create_listing_dependencies(db_session)

    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        monthly_rent=Decimal("15000.00"),
        size_sqm=size,
        description="Spacious apartment.",
    )

    db_session.add(listing)

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


@pytest.mark.parametrize("capacity", [0, -5])
def test_listing_rejects_non_positive_seating_capacity(db_session, capacity):
    user, property_type, area = create_listing_dependencies(db_session)

    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        monthly_rent=Decimal("15000.00"),
        seating_capacity=capacity,
        description="Event hall.",
    )

    db_session.add(listing)

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


def test_listing_rejects_invalid_lifecycle_status(db_session):
    user, property_type, area = create_listing_dependencies(db_session)

    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        monthly_rent=Decimal("15000.00"),
        description="Spacious apartment.",
        lifecycle_status="invalid_status",
    )

    db_session.add(listing)

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


def test_listing_rejects_invalid_availability_status(db_session):
    user, property_type, area = create_listing_dependencies(db_session)

    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        monthly_rent=Decimal("15000.00"),
        description="Spacious apartment.",
        availability_status="invalid_status",
    )

    db_session.add(listing)

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


def test_listing_photo_accepts_valid_record(db_session):
    user, property_type, area = create_listing_dependencies(db_session)

    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        monthly_rent=Decimal("15000.00"),
        description="Spacious apartment.",
    )

    db_session.add(listing)
    db_session.flush()

    photo = ListingPhoto(
        listing_id=listing.id,
        storage_key="listings/test/photo-1.jpg",
        position=0,
    )

    db_session.add(photo)
    db_session.commit()

    assert photo.id is not None
    assert photo.listing_id == listing.id


def test_listing_photo_rejects_negative_position(db_session):
    user, property_type, area = create_listing_dependencies(db_session)

    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        monthly_rent=Decimal("15000.00"),
        description="Spacious apartment.",
    )

    db_session.add(listing)
    db_session.flush()

    photo = ListingPhoto(
        listing_id=listing.id,
        storage_key="listings/test/photo-1.jpg",
        position=-1,
    )

    db_session.add(photo)

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


def test_listing_rejects_duplicate_photo_positions(db_session):
    user, property_type, area = create_listing_dependencies(db_session)

    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        monthly_rent=Decimal("15000.00"),
        description="Spacious apartment.",
    )

    db_session.add(listing)
    db_session.flush()

    first_photo = ListingPhoto(
        listing_id=listing.id,
        storage_key="listings/test/photo-1.jpg",
        position=0,
    )

    second_photo = ListingPhoto(
        listing_id=listing.id,
        storage_key="listings/test/photo-2.jpg",
        position=0,
    )

    db_session.add_all([first_photo, second_photo])

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


def test_listing_deletion_cascades_to_photos(db_session):
    user, property_type, area = create_listing_dependencies(db_session)

    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        monthly_rent=Decimal("15000.00"),
        description="Spacious apartment.",
    )

    db_session.add(listing)
    db_session.flush()

    photo = ListingPhoto(
        listing_id=listing.id,
        storage_key="listings/test/photo-1.jpg",
        position=0,
    )

    db_session.add(photo)
    db_session.commit()

    photo_id = photo.id

    db_session.delete(listing)
    db_session.commit()

    db_session.expire_all()

    assert db_session.get(ListingPhoto, photo_id) is None


def test_different_listings_can_have_same_photo_position(db_session):
    user, property_type, area = create_listing_dependencies(db_session)

    first_listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        monthly_rent=Decimal("15000.00"),
        description="First apartment.",
    )

    second_listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        monthly_rent=Decimal("18000.00"),
        description="Second apartment.",
    )

    db_session.add_all([first_listing, second_listing])
    db_session.flush()

    db_session.add_all(
        [
            ListingPhoto(
                listing_id=first_listing.id,
                storage_key="listings/first/photo.jpg",
                position=0,
            ),
            ListingPhoto(
                listing_id=second_listing.id,
                storage_key="listings/second/photo.jpg",
                position=0,
            ),
        ]
    )

    db_session.commit()

    assert db_session.query(ListingPhoto).count() == 2


def test_listing_accepts_multiple_ordered_photos(db_session):
    user, property_type, area = create_listing_dependencies(db_session)

    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        monthly_rent=Decimal("15000.00"),
        description="Spacious apartment.",
    )

    db_session.add(listing)
    db_session.flush()

    photos = [
        ListingPhoto(
            listing_id=listing.id,
            storage_key=f"listings/test/photo-{position}.jpg",
            position=position,
        )
        for position in range(3)
    ]

    db_session.add_all(photos)
    db_session.commit()

    assert len(photos) == 3
    assert [photo.position for photo in photos] == [0, 1, 2]


@pytest.mark.parametrize(
    ("decision", "reason"),
    [("approved", None), ("rejected", "Needs clearer photos.")],
)
def test_listing_review_accepts_valid_decisions(db_session, decision, reason):
    user, property_type, area = create_listing_dependencies(db_session)
    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        monthly_rent=Decimal("15000.00"),
        description="Spacious apartment.",
    )
    db_session.add(listing)
    db_session.flush()

    review = ListingReview(
        listing_id=listing.id,
        admin_id=user.id,
        decision=decision,
        reason=reason,
    )
    db_session.add(review)
    db_session.commit()

    assert review.id is not None
    assert review.listing_id == listing.id
    assert review.admin_id == user.id


@pytest.mark.parametrize(
    ("decision", "reason"),
    [
        ("invalid", None),
        ("approved", "unexpected reason"),
        ("rejected", None),
        ("rejected", "   "),
        ("rejected", "x" * 1001),
    ],
)
def test_listing_review_rejects_invalid_decisions_or_reasons(
    db_session,
    decision,
    reason,
):
    user, property_type, area = create_listing_dependencies(db_session)
    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        monthly_rent=Decimal("15000.00"),
        description="Spacious apartment.",
    )
    db_session.add(listing)
    db_session.flush()
    db_session.add(
        ListingReview(
            listing_id=listing.id,
            admin_id=user.id,
            decision=decision,
            reason=reason,
        )
    )

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()
