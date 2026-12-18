import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import event, select

from app.core.config import settings
from app.modules.catalogue.models import (
    CategoryTranslation,
    PropertyCategory,
    PropertyType,
    PropertyTypeTranslation,
)
from app.modules.listings.models import Listing, ListingPhoto, ListingReview
from app.modules.listings.schemas import ListingCreate, ListingUpdate
from app.modules.listings.service import (
    InsufficientListingPhotosError,
    InvalidAreaError,
    InvalidListingReviewReasonError,
    InvalidPropertyTypeError,
    InvalidSeatingCapacityError,
    ListingNotFoundError,
    ListingPhotoNotFoundError,
    ListingReviewStateConflictError,
    ListingSubmissionStateConflictError,
    ListingUpdateStateConflictError,
    MissingTranslationError,
    approve_listing,
    create_listing,
    get_owner_listings,
    get_pending_review_listings,
    get_public_listing,
    get_public_listings,
    get_recently_rented_listings,
    reject_listing,
    resolve_translation,
    submit_listing_for_review,
    update_listing,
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


def create_review_admin(db_session):
    admin = User(
        full_name="Review Admin",
        phone_number="+251911000099",
        password_hash="test-password-hash",
        is_admin=True,
    )
    db_session.add(admin)
    db_session.commit()
    return admin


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


def test_update_listing_applies_partial_updates(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )

    updated = update_listing(
        db_session,
        listing.id,
        owner.id,
        ListingUpdate(
            monthly_rent=Decimal("18000.00"),
            location_detail="  Near the park  ",
        ),
    )

    assert updated.monthly_rent == Decimal("18000.00")
    assert updated.location_detail == "Near the park"
    assert updated.description == "Spacious property."
    assert updated.property_type_id == property_type.id
    assert updated.area_id == area.id


def test_update_listing_hides_unknown_and_other_owner_listings(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )

    with pytest.raises(ListingNotFoundError):
        update_listing(
            db_session,
            listing.id,
            uuid.uuid4(),
            ListingUpdate(description="Updated description."),
        )

    with pytest.raises(ListingNotFoundError):
        update_listing(
            db_session,
            uuid.uuid4(),
            owner.id,
            ListingUpdate(description="Updated description."),
        )


@pytest.mark.parametrize(
    "lifecycle_status",
    ["pending_review", "approved_unpaid", "published", "expired", "archived"],
)
def test_update_listing_rejects_non_editable_lifecycle_states(
    db_session,
    lifecycle_status,
):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    listing.lifecycle_status = lifecycle_status
    db_session.commit()

    with pytest.raises(ListingUpdateStateConflictError):
        update_listing(
            db_session,
            listing.id,
            owner.id,
            ListingUpdate(description="Updated description."),
        )

    db_session.refresh(listing)
    assert listing.description == "Spacious property."


def test_update_listing_rolls_back_after_database_failure(db_session, monkeypatch):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )

    def fail_commit():
        raise RuntimeError("database commit failed")

    monkeypatch.setattr(db_session, "commit", fail_commit)

    with pytest.raises(RuntimeError, match="database commit failed"):
        update_listing(
            db_session,
            listing.id,
            owner.id,
            ListingUpdate(description="Updated description."),
        )

    db_session.refresh(listing)
    assert listing.description == "Spacious property."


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


def test_approve_listing_records_review_without_publishing(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    listing.lifecycle_status = "pending_review"
    db_session.commit()
    admin = create_review_admin(db_session)

    approved = approve_listing(db_session, listing.id, admin.id)
    review = db_session.scalar(
        select(ListingReview).where(ListingReview.listing_id == listing.id)
    )

    assert approved.lifecycle_status == "approved_unpaid"
    assert approved.expires_at is None
    assert approved.latest_review_decision == "approved"
    assert approved.rejection_reason is None
    assert review is not None
    assert review.admin_id == admin.id
    assert review.decision == "approved"
    assert review.reason is None


def test_reject_listing_normalizes_and_records_reason(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    listing.lifecycle_status = "pending_review"
    db_session.commit()
    admin = create_review_admin(db_session)

    rejected = reject_listing(
        db_session,
        listing.id,
        admin.id,
        "  Add clearer photos.  ",
    )
    review = db_session.scalar(
        select(ListingReview).where(ListingReview.listing_id == listing.id)
    )

    assert rejected.lifecycle_status == "rejected"
    assert rejected.latest_review_decision == "rejected"
    assert rejected.rejection_reason == "Add clearer photos."
    assert review is not None
    assert review.admin_id == admin.id
    assert review.decision == "rejected"
    assert review.reason == "Add clearer photos."


def test_reject_listing_rejects_blank_reason(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    listing.lifecycle_status = "pending_review"
    db_session.commit()
    admin = create_review_admin(db_session)

    with pytest.raises(InvalidListingReviewReasonError):
        reject_listing(db_session, listing.id, admin.id, "   ")

    db_session.refresh(listing)
    assert listing.lifecycle_status == "pending_review"
    assert db_session.scalars(select(ListingReview)).all() == []


@pytest.mark.parametrize(
    ("decision", "lifecycle_status"),
    [
        (decision, lifecycle_status)
        for decision in ("approve", "reject")
        for lifecycle_status in (
            "draft",
            "rejected",
            "approved_unpaid",
            "published",
            "expired",
            "archived",
        )
    ],
)
def test_listing_review_rejects_non_pending_states(
    db_session,
    decision,
    lifecycle_status,
):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    listing.lifecycle_status = lifecycle_status
    db_session.commit()

    with pytest.raises(ListingReviewStateConflictError):
        if decision == "approve":
            approve_listing(db_session, listing.id, uuid.uuid4())
        else:
            reject_listing(
                db_session,
                listing.id,
                uuid.uuid4(),
                "Please correct the listing.",
            )

    db_session.refresh(listing)
    assert listing.lifecycle_status == lifecycle_status
    assert db_session.scalars(select(ListingReview)).all() == []


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_listing_review_returns_not_found_for_unknown_listing(db_session, decision):
    with pytest.raises(ListingNotFoundError):
        if decision == "approve":
            approve_listing(db_session, uuid.uuid4(), uuid.uuid4())
        else:
            reject_listing(
                db_session,
                uuid.uuid4(),
                uuid.uuid4(),
                "Please correct the listing.",
            )


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_listing_review_rolls_back_on_commit_failure(
    db_session,
    monkeypatch,
    decision,
):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    listing.lifecycle_status = "pending_review"
    db_session.commit()
    admin = create_review_admin(db_session)

    def fail_commit():
        raise RuntimeError("database commit failed")

    monkeypatch.setattr(db_session, "commit", fail_commit)

    with pytest.raises(RuntimeError, match="database commit failed"):
        if decision == "approve":
            approve_listing(db_session, listing.id, admin.id)
        else:
            reject_listing(
                db_session,
                listing.id,
                admin.id,
                "Please correct the listing.",
            )

    db_session.refresh(listing)
    assert listing.lifecycle_status == "pending_review"
    assert db_session.scalars(select(ListingReview)).all() == []


def test_review_history_is_preserved_across_resubmission_and_approval(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    add_listing_photos(db_session, listing, settings.MIN_PHOTOS_PER_LISTING)
    listing.lifecycle_status = "pending_review"
    db_session.commit()
    admin = create_review_admin(db_session)

    reject_listing(db_session, listing.id, admin.id, "  Update the photos.  ")
    rejection = db_session.scalar(
        select(ListingReview).where(
            ListingReview.listing_id == listing.id,
            ListingReview.decision == "rejected",
        )
    )
    assert rejection is not None
    rejection_id = rejection.id
    original_reason = rejection.reason
    original_created_at = rejection.created_at

    resubmitted = submit_listing_for_review(db_session, listing.id, owner.id)
    assert resubmitted.latest_review_decision == "rejected"
    assert resubmitted.rejection_reason == "Update the photos."

    approved = approve_listing(db_session, listing.id, admin.id)
    reviews = db_session.scalars(
        select(ListingReview).where(ListingReview.listing_id == listing.id)
    ).all()
    preserved_rejection = db_session.get(ListingReview, rejection_id)

    assert len(reviews) == 2
    assert approved.lifecycle_status == "approved_unpaid"
    assert approved.latest_review_decision == "approved"
    assert preserved_rejection is not None
    assert preserved_rejection.reason == original_reason == "Update the photos."
    assert preserved_rejection.created_at == original_created_at
    assert {review.decision for review in reviews} == {"approved", "rejected"}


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


def test_get_owner_listings_orders_results_and_uses_latest_review_once(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)
    newest_listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    reviewed_listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    other_owner = User(
        full_name="Other Listing Owner",
        phone_number="+251911000098",
        password_hash="test-password-hash",
    )
    db_session.add(other_owner)
    db_session.commit()
    other_listing = create_listing(
        db_session,
        other_owner.id,
        create_listing_data(property_type, area),
    )
    tied_listing_created_at = datetime(2026, 1, 1, tzinfo=UTC)
    newest_listing.id = uuid.UUID("00000000-0000-0000-0000-000000000002")
    reviewed_listing.id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    newest_listing.created_at = tied_listing_created_at
    reviewed_listing.created_at = tied_listing_created_at
    other_listing.created_at = tied_listing_created_at
    db_session.flush()

    older_created_at = datetime(2025, 1, 1, tzinfo=UTC)
    tied_review_time = datetime(2026, 2, 1, tzinfo=UTC)
    db_session.add_all(
        [
            ListingReview(
                id=uuid.UUID("ffffffff-ffff-ffff-ffff-ffffffffffff"),
                listing_id=reviewed_listing.id,
                admin_id=owner.id,
                decision="rejected",
                reason="Older rejection.",
                created_at=older_created_at,
            ),
            ListingReview(
                id=uuid.UUID("00000000-0000-0000-0000-000000000002"),
                listing_id=reviewed_listing.id,
                admin_id=owner.id,
                decision="approved",
                reason=None,
                created_at=tied_review_time,
            ),
            ListingReview(
                id=uuid.UUID("00000000-0000-0000-0000-000000000003"),
                listing_id=reviewed_listing.id,
                admin_id=owner.id,
                decision="rejected",
                reason="Latest rejection.",
                created_at=tied_review_time,
            ),
        ]
    )
    db_session.commit()

    review_queries = []

    def capture_review_query(
        connection,
        cursor,
        statement,
        parameters,
        context,
        executemany,
    ):
        lowered_statement = statement.lower()
        if lowered_statement.lstrip().startswith("select") and (
            "listing_reviews" in lowered_statement
        ):
            review_queries.append(statement)

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", capture_review_query)
    try:
        results = get_owner_listings(db_session, owner.id)
    finally:
        event.remove(engine, "before_cursor_execute", capture_review_query)

    assert [listing.id for listing in results] == [
        newest_listing.id,
        reviewed_listing.id,
    ]
    assert results[0].latest_review_decision is None
    assert results[0].rejection_reason is None
    assert results[1].latest_review_decision == "rejected"
    assert results[1].rejection_reason == "Latest rejection."
    assert len(review_queries) == 1
    assert other_listing.id not in {listing.id for listing in results}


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
