import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import event

from app.core.config import settings
from app.modules.catalogue.models import (
    CategoryTranslation,
    PropertyCategory,
    PropertyType,
    PropertyTypeTranslation,
)
from app.modules.listings.models import Listing, ListingPhoto
from app.modules.listings.schemas import ListingCreate
from app.modules.listings.service import (
    InsufficientListingPhotosError,
    InvalidAreaError,
    InvalidPropertyTypeError,
    InvalidSeatingCapacityError,
    ListingPhotoNotFoundError,
    ListingSubmissionStateConflictError,
    MissingTranslationError,
    create_listing,
    get_pending_review_listings,
    get_public_listing,
    get_public_listings,
    get_recently_rented_listings,
    resolve_translation,
    submit_listing_for_review,
)
from app.modules.locations.models import (
    Area,
    AreaTranslation,
    Neighborhood,
    NeighborhoodTranslation,
    Town,
    TownTranslation,
)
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


def add_listing_photos(db_session, listing, count, insertion_order=None):
    positions = range(count) if insertion_order is None else insertion_order
    photos = [
        ListingPhoto(
            listing_id=listing.id,
            storage_key=f"test/{listing.id}/{position}",
            position=position,
        )
        for position in positions
    ]
    db_session.add_all(photos)
    db_session.flush()
    return photos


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
    assert listing.lifecycle_status == "draft"
    assert listing.availability_status == "available"


def test_submit_listing_for_review_successfully(db_session):
    user, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        user.id,
        create_listing_data(property_type, area),
    )
    add_listing_photos(db_session, listing, settings.MIN_PHOTOS_PER_LISTING)

    submitted = submit_listing_for_review(db_session, listing.id, user.id)

    assert submitted.id == listing.id
    assert submitted.lifecycle_status == "pending_review"


def test_submit_listing_requires_configured_minimum_photo_count(db_session):
    user, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        user.id,
        create_listing_data(property_type, area),
    )
    add_listing_photos(
        db_session,
        listing,
        settings.MIN_PHOTOS_PER_LISTING - 1,
    )

    with pytest.raises(
        InsufficientListingPhotosError,
        match=f"At least {settings.MIN_PHOTOS_PER_LISTING} photos are required",
    ):
        submit_listing_for_review(db_session, listing.id, user.id)

    db_session.refresh(listing)
    assert listing.lifecycle_status == "draft"


def test_rejected_listing_can_be_resubmitted_after_adding_photos(db_session):
    user, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        user.id,
        create_listing_data(property_type, area),
    )
    listing.lifecycle_status = "rejected"
    db_session.commit()

    with pytest.raises(InsufficientListingPhotosError):
        submit_listing_for_review(db_session, listing.id, user.id)

    assert listing.lifecycle_status == "rejected"
    add_listing_photos(db_session, listing, settings.MIN_PHOTOS_PER_LISTING)

    submitted = submit_listing_for_review(db_session, listing.id, user.id)

    assert submitted.lifecycle_status == "pending_review"


@pytest.mark.parametrize(
    "lifecycle_status",
    ["pending_review", "approved_unpaid", "published", "expired", "archived"],
)
def test_submit_listing_rejects_invalid_lifecycle_state(
    db_session,
    lifecycle_status,
):
    user, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        user.id,
        create_listing_data(property_type, area),
    )
    listing.lifecycle_status = lifecycle_status
    db_session.commit()

    with pytest.raises(ListingSubmissionStateConflictError):
        submit_listing_for_review(db_session, listing.id, user.id)

    db_session.refresh(listing)
    assert listing.lifecycle_status == lifecycle_status


def test_submit_listing_hides_unknown_and_other_owner_listings(db_session):
    user, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        user.id,
        create_listing_data(property_type, area),
    )

    with pytest.raises(ListingPhotoNotFoundError):
        submit_listing_for_review(db_session, uuid.uuid4(), user.id)

    with pytest.raises(ListingPhotoNotFoundError):
        submit_listing_for_review(db_session, listing.id, uuid.uuid4())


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
    assert listing.lifecycle_status == "draft"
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


def test_resolve_translation_uses_requested_locale():
    translations = [
        SimpleNamespace(locale="om", label="Mana jireenyaa"),
        SimpleNamespace(locale="en", label="Residential"),
        SimpleNamespace(locale="am", label="መኖሪያ"),
    ]

    result = resolve_translation(translations, "en")

    assert result == "Residential"


def test_resolve_translation_falls_back_to_oromo():
    translations = [
        SimpleNamespace(locale="om", label="Mana jireenyaa"),
        SimpleNamespace(locale="am", label="መኖሪያ"),
    ]

    result = resolve_translation(translations, "en")

    assert result == "Mana jireenyaa"


def test_resolve_translation_falls_back_to_english():
    translations = [
        SimpleNamespace(locale="en", label="Residential"),
        SimpleNamespace(locale="am", label="መኖሪያ"),
    ]

    result = resolve_translation(translations, "om")

    assert result == "Residential"


def test_resolve_translation_uses_amharic_when_it_is_the_only_option():
    translations = [
        SimpleNamespace(locale="am", label="መኖሪያ"),
    ]

    result = resolve_translation(translations, "om")

    assert result == "መኖሪያ"


def test_resolve_translation_raises_error_when_no_translation_exists():
    with pytest.raises(MissingTranslationError):
        resolve_translation([], "om")


def create_public_listing_dependencies(db_session):
    user, property_type, area = create_listing_dependencies(db_session)

    category = property_type.category
    neighborhood = area.neighborhood
    town = neighborhood.town

    db_session.add_all(
        [
            CategoryTranslation(
                category_id=category.id,
                locale="om",
                label="Mana jireenyaa",
            ),
            PropertyTypeTranslation(
                property_type_id=property_type.id,
                locale="om",
                label="Mana",
            ),
            TownTranslation(
                town_id=town.id,
                locale="om",
                label="Shashamannee",
            ),
            NeighborhoodTranslation(
                neighborhood_id=neighborhood.id,
                locale="om",
                label="Abosto",
            ),
            AreaTranslation(
                area_id=area.id,
                locale="om",
                label="Naannoo 01",
            ),
        ]
    )

    db_session.flush()

    return user, property_type, area


def create_public_listing(
    db_session,
    user,
    property_type,
    area,
    **overrides,
):
    listing_data = {
        "owner_id": user.id,
        "property_type_id": property_type.id,
        "area_id": area.id,
        "monthly_rent": Decimal("15000.00"),
        "description": "Spacious property.",
        "lifecycle_status": "published",
        "availability_status": "available",
    }

    listing_data.update(overrides)

    listing = Listing(**listing_data)

    db_session.add(listing)
    db_session.flush()

    return listing


def test_get_public_listings_returns_available_listings(db_session):
    user, property_type, area = create_public_listing_dependencies(db_session)

    listing = create_public_listing(
        db_session,
        user,
        property_type,
        area,
    )
    photos = add_listing_photos(
        db_session,
        listing,
        3,
        insertion_order=[2, 0, 1],
    )

    results = get_public_listings(db_session, "om")

    assert len(results) == 1

    result = results[0]

    assert result.id == listing.id
    assert result.category.label == "Mana jireenyaa"
    assert result.property_type.label == "Mana"
    assert result.location.town.label == "Shashamannee"
    assert result.location.neighborhood.label == "Abosto"
    assert result.location.area.label == "Naannoo 01"
    assert [photo.position for photo in result.photos] == [0, 1, 2]
    assert [photo.id for photo in result.photos] == [
        photo.id for photo in sorted(photos, key=lambda photo: photo.position)
    ]
    assert [photo.url for photo in result.photos] == [
        f"/listings/{listing.id}/photos/{photo.id}/file"
        for photo in sorted(photos, key=lambda photo: photo.position)
    ]
    assert "storage_key" not in result.model_dump_json()


def test_get_pending_review_listings_includes_review_data_and_batches_photos(
    db_session,
):
    owner, property_type, area = create_public_listing_dependencies(db_session)
    listings = [
        create_public_listing(
            db_session,
            owner,
            property_type,
            area,
            lifecycle_status="pending_review",
        )
        for _ in range(2)
    ]
    photos_by_listing = {
        listing.id: add_listing_photos(
            db_session,
            listing,
            2,
            insertion_order=[1, 0],
        )
        for listing in listings
    }
    photo_queries = []

    def capture_photo_query(
        connection,
        cursor,
        statement,
        parameters,
        context,
        executemany,
    ):
        lowered_statement = statement.lower()
        if lowered_statement.lstrip().startswith("select") and (
            "from listing_photos" in lowered_statement
        ):
            photo_queries.append(statement)

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", capture_photo_query)
    try:
        results = get_pending_review_listings(db_session, "om")
    finally:
        event.remove(engine, "before_cursor_execute", capture_photo_query)

    assert len(results) == 2
    assert len(photo_queries) == 1

    results_by_id = {result.id: result for result in results}
    for listing in listings:
        result = results_by_id[listing.id]
        photos = sorted(
            photos_by_listing[listing.id],
            key=lambda photo: photo.position,
        )

        assert result.lifecycle_status == "pending_review"
        assert result.owner.id == owner.id
        assert result.owner.full_name == owner.full_name
        assert result.owner.phone_number == owner.phone_number
        assert result.owner.email == owner.email
        assert result.category.label == "Mana jireenyaa"
        assert result.property_type.label == "Mana"
        assert result.location.town.label == "Shashamannee"
        assert [photo.position for photo in result.photos] == [0, 1]
        assert [photo.id for photo in result.photos] == [photo.id for photo in photos]
        assert [photo.url for photo in result.photos] == [
            f"/listings/{listing.id}/photos/{photo.id}/file" for photo in photos
        ]
        assert "storage_key" not in result.model_dump_json()


def test_get_pending_review_listings_returns_empty_queue(db_session):
    assert get_pending_review_listings(db_session, "om") == []


def test_get_public_listings_excludes_unavailable_listings(db_session):
    user, property_type, area = create_public_listing_dependencies(db_session)

    create_public_listing(
        db_session,
        user,
        property_type,
        area,
        availability_status="unavailable",
    )

    results = get_public_listings(db_session, "om")

    assert results == []


def test_get_public_listings_excludes_expired_listings(db_session):
    user, property_type, area = create_public_listing_dependencies(db_session)

    create_public_listing(
        db_session,
        user,
        property_type,
        area,
        expires_at=datetime.now(UTC) - timedelta(days=1),
    )

    results = get_public_listings(db_session, "om")

    assert results == []


def test_get_public_listings_excludes_active_holds(db_session):
    user, property_type, area = create_public_listing_dependencies(db_session)

    create_public_listing(
        db_session,
        user,
        property_type,
        area,
        hold_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )

    results = get_public_listings(db_session, "om")

    assert results == []


def test_get_public_listings_excludes_inactive_owners(db_session):
    user, property_type, area = create_public_listing_dependencies(db_session)

    user.is_active = False

    create_public_listing(
        db_session,
        user,
        property_type,
        area,
    )

    results = get_public_listings(db_session, "om")

    assert results == []


def test_get_public_listing_returns_none_for_non_public_listing(db_session):
    user, property_type, area = create_public_listing_dependencies(db_session)

    listing = create_public_listing(
        db_session,
        user,
        property_type,
        area,
        lifecycle_status="pending_review",
    )

    result = get_public_listing(db_session, listing.id, "om")

    assert result is None


def test_get_public_listing_returns_public_details(db_session):
    user, property_type, area = create_public_listing_dependencies(db_session)

    listing = create_public_listing(
        db_session,
        user,
        property_type,
        area,
    )
    photos = add_listing_photos(db_session, listing, 2)

    result = get_public_listing(db_session, listing.id, "om")

    assert result is not None
    assert result.id == listing.id
    assert result.monthly_rent == Decimal("15000.00")
    assert [photo.id for photo in result.photos] == [photo.id for photo in photos]
    assert [photo.url for photo in result.photos] == [
        f"/listings/{listing.id}/photos/{photo.id}/file" for photo in photos
    ]


def test_get_public_listing_returns_empty_photos_when_listing_has_none(db_session):
    user, property_type, area = create_public_listing_dependencies(db_session)
    listing = create_public_listing(
        db_session,
        user,
        property_type,
        area,
    )

    result = get_public_listing(db_session, listing.id, "om")

    assert result is not None
    assert result.photos == []


def test_public_listing_response_does_not_expose_private_fields(db_session):
    user, property_type, area = create_public_listing_dependencies(db_session)

    listing = create_public_listing(
        db_session,
        user,
        property_type,
        area,
    )

    result = get_public_listing(db_session, listing.id, "om")

    assert result is not None

    response_fields = set(result.model_dump().keys())

    assert "owner_id" not in response_fields
    assert "phone_number" not in response_fields
    assert "password_hash" not in response_fields
    assert "storage_key" not in response_fields


def test_get_recently_rented_listings_returns_recent_records(
    db_session,
    monkeypatch,
):
    from app.core.config import settings

    monkeypatch.setattr(settings, "RECENTLY_RENTED_DISPLAY_DAYS", 30)

    user, property_type, area = create_public_listing_dependencies(db_session)

    listing = create_public_listing(
        db_session,
        user,
        property_type,
        area,
        availability_status="rented",
        rented_at=datetime.now(UTC) - timedelta(days=5),
    )
    photos = add_listing_photos(db_session, listing, 2)

    results = get_recently_rented_listings(db_session, "om")

    assert len(results) == 1
    assert results[0].id == listing.id
    assert [photo.id for photo in results[0].photos] == [photo.id for photo in photos]


def test_get_recently_rented_listings_excludes_old_records(
    db_session,
    monkeypatch,
):
    from app.core.config import settings

    monkeypatch.setattr(settings, "RECENTLY_RENTED_DISPLAY_DAYS", 30)

    user, property_type, area = create_public_listing_dependencies(db_session)

    create_public_listing(
        db_session,
        user,
        property_type,
        area,
        availability_status="rented",
        rented_at=datetime.now(UTC) - timedelta(days=40),
    )

    results = get_recently_rented_listings(db_session, "om")

    assert results == []


@pytest.mark.parametrize(
    "entity_name",
    [
        "category",
        "property_type",
        "town",
        "neighborhood",
        "area",
    ],
)
def test_get_public_listings_excludes_inactive_dependencies(
    db_session,
    entity_name,
):
    user, property_type, area = create_public_listing_dependencies(db_session)

    entities = {
        "category": property_type.category,
        "property_type": property_type,
        "town": area.neighborhood.town,
        "neighborhood": area.neighborhood,
        "area": area,
    }

    entities[entity_name].is_active = False

    create_public_listing(
        db_session,
        user,
        property_type,
        area,
    )

    results = get_public_listings(db_session, "om")

    assert results == []


def test_get_public_listings_rejects_missing_category_translation(db_session):
    user, property_type, area = create_public_listing_dependencies(db_session)

    property_type.category.translations.clear()

    create_public_listing(
        db_session,
        user,
        property_type,
        area,
    )

    with pytest.raises(MissingTranslationError):
        get_public_listings(db_session, "om")
