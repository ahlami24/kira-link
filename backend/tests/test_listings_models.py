from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.modules.catalogue.models import PropertyCategory, PropertyType
from app.modules.listings.models import (
    Listing,
    ListingPhoto,
    ListingReview,
    ListingRevision,
    ListingRevisionReview,
)
from app.modules.locations.models import Area, Neighborhood, Town
from app.modules.users.models import User


def revision_snapshot(listing):
    return {
        "property_type_id": str(listing.property_type_id),
        "area_id": str(listing.area_id),
        "title": listing.title,
        "description_locale": listing.description_locale,
        "rent_amount": str(listing.rent_amount),
        "rent_period": listing.rent_period,
        "size_sqm": (None if listing.size_sqm is None else str(listing.size_sqm)),
        "seating_capacity": listing.seating_capacity,
        "description": listing.description,
        "location_detail": listing.location_detail,
    }


def create_listing_revision(
    db_session,
    listing,
    *,
    revision_number=1,
    status="draft",
    supersedes_revision_id=None,
    base_listing_version=1,
    base_snapshot=None,
    proposed_snapshot=None,
):
    snapshot = revision_snapshot(listing)
    return ListingRevision(
        listing_id=listing.id,
        revision_number=revision_number,
        created_by_id=listing.owner_id,
        supersedes_revision_id=supersedes_revision_id,
        status=status,
        base_listing_version=base_listing_version,
        base_snapshot=snapshot if base_snapshot is None else base_snapshot,
        proposed_snapshot=(
            snapshot if proposed_snapshot is None else proposed_snapshot
        ),
    )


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
        rent_amount=Decimal("15000.00"),
        description="Spacious apartment.",
    )

    db_session.add(listing)
    db_session.commit()

    assert listing.id is not None
    assert listing.title == "Untitled listing"
    assert listing.description_locale == "om"
    assert listing.rent_period == "monthly"
    assert listing.lifecycle_status == "draft"
    assert listing.availability_status == "available"
    assert listing.content_version == 1


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("title", ""),
        ("description_locale", "xx"),
        ("rent_period", "fortnightly"),
    ],
)
def test_listing_rejects_invalid_content_fields(db_session, field, value):
    user, property_type, area = create_listing_dependencies(db_session)

    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        rent_amount=Decimal("15000.00"),
        description="Spacious apartment.",
        **{field: value},
    )
    db_session.add(listing)

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


@pytest.mark.parametrize("content_version", [0, -1])
def test_listing_rejects_non_positive_content_version(
    db_session,
    content_version,
):
    user, property_type, area = create_listing_dependencies(db_session)

    db_session.add(
        Listing(
            owner_id=user.id,
            property_type_id=property_type.id,
            area_id=area.id,
            rent_amount=Decimal("15000.00"),
            description="Spacious apartment.",
            content_version=content_version,
        )
    )

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


@pytest.mark.parametrize("rent", [Decimal("0"), Decimal("-100")])
def test_listing_rejects_non_positive_rent(db_session, rent):
    user, property_type, area = create_listing_dependencies(db_session)

    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        rent_amount=rent,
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
        rent_amount=Decimal("15000.00"),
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
        rent_amount=Decimal("15000.00"),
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
        rent_amount=Decimal("15000.00"),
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
        rent_amount=Decimal("15000.00"),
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
        rent_amount=Decimal("15000.00"),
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
        rent_amount=Decimal("15000.00"),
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
        rent_amount=Decimal("15000.00"),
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
        rent_amount=Decimal("15000.00"),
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
        rent_amount=Decimal("15000.00"),
        description="First apartment.",
    )

    second_listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        rent_amount=Decimal("18000.00"),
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
        rent_amount=Decimal("15000.00"),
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
        rent_amount=Decimal("15000.00"),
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
        rent_amount=Decimal("15000.00"),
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


def test_listing_revision_accepts_required_snapshots(db_session):
    user, property_type, area = create_listing_dependencies(db_session)
    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        rent_amount=Decimal("15000.00"),
        description="Spacious apartment.",
    )
    db_session.add(listing)
    db_session.flush()

    revision = create_listing_revision(db_session, listing)
    db_session.add(revision)
    db_session.commit()

    assert revision.id is not None
    assert revision.listing_id == listing.id
    assert revision.created_by_id == user.id
    assert revision.revision_number == 1
    assert revision.status == "draft"
    assert revision.base_listing_version == 1
    assert revision.snapshot_schema_version == 2
    assert set(revision.base_snapshot) == {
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
    }
    assert revision.base_snapshot["property_type_id"] == str(property_type.id)
    assert revision.base_snapshot["rent_amount"] == "15000.00"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("revision_number", 0),
        ("base_listing_version", 0),
        ("snapshot_schema_version", 0),
    ],
)
def test_listing_revision_rejects_non_positive_values(
    db_session,
    field,
    value,
):
    user, property_type, area = create_listing_dependencies(db_session)
    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        rent_amount=Decimal("15000.00"),
        description="Spacious apartment.",
    )
    db_session.add(listing)
    db_session.flush()

    revision = create_listing_revision(db_session, listing)
    setattr(revision, field, value)
    db_session.add(revision)

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


@pytest.mark.parametrize(
    "status",
    ["invalid", "approved", "published"],
)
def test_listing_revision_rejects_invalid_status(db_session, status):
    user, property_type, area = create_listing_dependencies(db_session)
    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        rent_amount=Decimal("15000.00"),
        description="Spacious apartment.",
    )
    db_session.add(listing)
    db_session.flush()
    db_session.add(create_listing_revision(db_session, listing, status=status))

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


@pytest.mark.parametrize("snapshot_field", ["base_snapshot", "proposed_snapshot"])
def test_listing_revision_requires_all_snapshot_fields(
    db_session,
    snapshot_field,
):
    user, property_type, area = create_listing_dependencies(db_session)
    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        rent_amount=Decimal("15000.00"),
        description="Spacious apartment.",
    )
    db_session.add(listing)
    db_session.flush()

    snapshot = revision_snapshot(listing)
    del snapshot["location_detail"]
    revision = create_listing_revision(db_session, listing)
    setattr(revision, snapshot_field, snapshot)
    db_session.add(revision)

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


def test_listing_revision_requires_snapshot_objects(db_session):
    user, property_type, area = create_listing_dependencies(db_session)
    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        rent_amount=Decimal("15000.00"),
        description="Spacious apartment.",
    )
    db_session.add(listing)
    db_session.flush()
    revision = create_listing_revision(db_session, listing)
    revision.proposed_snapshot = ["not", "an", "object"]
    db_session.add(revision)

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


@pytest.mark.parametrize("snapshot_field", ["base_snapshot", "proposed_snapshot"])
def test_listing_revision_requires_both_snapshot_columns(
    db_session,
    snapshot_field,
):
    user, property_type, area = create_listing_dependencies(db_session)
    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        rent_amount=Decimal("15000.00"),
        description="Spacious apartment.",
    )
    db_session.add(listing)
    db_session.flush()
    revision = create_listing_revision(db_session, listing)
    setattr(revision, snapshot_field, None)
    db_session.add(revision)

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


def test_listing_revision_number_is_unique_per_listing(db_session):
    user, property_type, area = create_listing_dependencies(db_session)
    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        rent_amount=Decimal("15000.00"),
        description="Spacious apartment.",
    )
    db_session.add(listing)
    db_session.flush()
    db_session.add_all(
        [
            create_listing_revision(db_session, listing, status="rejected"),
            create_listing_revision(db_session, listing, status="applied"),
        ]
    )

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


def test_listing_revision_correction_must_reference_same_listing(db_session):
    user, property_type, area = create_listing_dependencies(db_session)
    first_listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        rent_amount=Decimal("15000.00"),
        description="First apartment.",
    )
    second_listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        rent_amount=Decimal("18000.00"),
        description="Second apartment.",
    )
    db_session.add_all([first_listing, second_listing])
    db_session.flush()
    parent = create_listing_revision(
        db_session,
        first_listing,
        status="rejected",
    )
    db_session.add(parent)
    db_session.flush()
    correction = create_listing_revision(
        db_session,
        second_listing,
        supersedes_revision_id=parent.id,
    )
    db_session.add(correction)

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


def test_listing_revision_allows_only_one_active_revision_per_listing(db_session):
    user, property_type, area = create_listing_dependencies(db_session)
    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        rent_amount=Decimal("15000.00"),
        description="Spacious apartment.",
    )
    db_session.add(listing)
    db_session.flush()
    db_session.add(create_listing_revision(db_session, listing, status="draft"))
    db_session.commit()

    db_session.add(
        create_listing_revision(
            db_session,
            listing,
            revision_number=2,
            status="pending_review",
        )
    )

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


@pytest.mark.parametrize(
    ("decision", "reason"),
    [("approved", None), ("rejected", "Needs clearer photos.")],
)
def test_listing_revision_review_accepts_valid_decisions(
    db_session,
    decision,
    reason,
):
    user, property_type, area = create_listing_dependencies(db_session)
    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        rent_amount=Decimal("15000.00"),
        description="Spacious apartment.",
    )
    db_session.add(listing)
    db_session.flush()
    revision = create_listing_revision(db_session, listing, status="pending_review")
    db_session.add(revision)
    db_session.flush()
    review = ListingRevisionReview(
        revision_id=revision.id,
        admin_id=user.id,
        decision=decision,
        reason=reason,
    )
    db_session.add(review)
    db_session.commit()

    assert review.id is not None
    assert review.revision_id == revision.id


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
def test_listing_revision_review_rejects_invalid_decisions_or_reasons(
    db_session,
    decision,
    reason,
):
    user, property_type, area = create_listing_dependencies(db_session)
    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        rent_amount=Decimal("15000.00"),
        description="Spacious apartment.",
    )
    db_session.add(listing)
    db_session.flush()
    revision = create_listing_revision(db_session, listing)
    db_session.add(revision)
    db_session.flush()
    db_session.add(
        ListingRevisionReview(
            revision_id=revision.id,
            admin_id=user.id,
            decision=decision,
            reason=reason,
        )
    )

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


def test_listing_revision_allows_only_one_review_decision(db_session):
    user, property_type, area = create_listing_dependencies(db_session)
    listing = Listing(
        owner_id=user.id,
        property_type_id=property_type.id,
        area_id=area.id,
        rent_amount=Decimal("15000.00"),
        description="Spacious apartment.",
    )
    db_session.add(listing)
    db_session.flush()
    revision = create_listing_revision(db_session, listing)
    db_session.add(revision)
    db_session.flush()
    db_session.add(
        ListingRevisionReview(
            revision_id=revision.id,
            admin_id=user.id,
            decision="approved",
        )
    )
    db_session.commit()
    db_session.add(
        ListingRevisionReview(
            revision_id=revision.id,
            admin_id=user.id,
            decision="rejected",
            reason="Please correct the listing.",
        )
    )

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()
