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
    PropertyFieldDefinition,
    PropertyFieldOption,
    PropertyType,
    PropertyTypeField,
    PropertyTypeRentalPeriod,
    PropertyTypeTranslation,
)
from app.modules.listings.models import (
    Listing,
    ListingPhoto,
    ListingReview,
    ListingRevision,
    ListingRevisionReview,
)
from app.modules.listings.schemas import ListingCreate, ListingUpdate
from app.modules.listings.service import (
    InsufficientListingPhotosError,
    InvalidAreaError,
    InvalidDynamicFieldValuesError,
    InvalidListingReviewReasonError,
    InvalidListingRevisionReviewReasonError,
    InvalidPropertyTypeError,
    InvalidRentalPeriodError,
    InvalidSeatingCapacityError,
    ListingAvailabilityStateConflictError,
    ListingNotFoundError,
    ListingPhotoNotFoundError,
    ListingReviewStateConflictError,
    ListingRevisionConflictError,
    ListingRevisionNotFoundError,
    ListingRevisionStateConflictError,
    ListingSubmissionStateConflictError,
    ListingUpdateStateConflictError,
    MissingTranslationError,
    approve_listing,
    approve_listing_revision,
    create_listing,
    create_listing_revision,
    get_listing_id_for_revision,
    get_listing_photo,
    get_owner_listings,
    get_pending_review_listings,
    get_public_listing,
    get_public_listings,
    get_recently_rented_listings,
    reject_listing,
    reject_listing_revision,
    resolve_translation,
    submit_listing_for_review,
    submit_listing_revision,
    update_listing,
    update_listing_availability,
    update_listing_revision,
)
from app.modules.locations.models import (
    Area,
    AreaTranslation,
    Neighborhood,
    NeighborhoodTranslation,
    Town,
    TownTranslation,
)
from app.modules.payments.models import ListingFeePlan, PaymentOrder
from app.modules.promotions.models import (
    ListingPromotion,
    PromotionPlan,
    PromotionType,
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
    db_session.add_all(
        [
            PropertyTypeRentalPeriod(
                property_type_id=property_type.id,
                period=period,
                display_order=order,
                is_active=True,
            )
            for order, period in enumerate(
                ("hourly", "daily", "weekly", "monthly", "yearly")
            )
        ]
    )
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
        "title": "Spacious property",
        "description_locale": "en",
        "rent_amount": Decimal("15000.00"),
        "rent_period": "monthly",
        "description": "Spacious property.",
    }

    data.update(overrides)

    return ListingCreate(**data)


def create_listing_fee_plan(
    db_session,
    owner,
    property_type,
    *,
    amount,
    validity_days=30,
    town_id=None,
):
    plan = ListingFeePlan(
        property_type_id=property_type.id,
        town_id=town_id,
        version=1,
        amount=Decimal(amount),
        currency="ETB",
        validity_days=validity_days,
        is_active=True,
        created_by=owner.id,
    )
    db_session.add(plan)
    db_session.flush()
    return plan


def create_dynamic_field(
    db_session,
    property_type,
    key,
    field_type,
    *,
    required=False,
    options=(),
):
    field = PropertyFieldDefinition(
        key=key,
        field_type=field_type,
        is_active=True,
    )
    db_session.add(field)
    db_session.flush()

    for index, value in enumerate(options):
        db_session.add(
            PropertyFieldOption(
                field_id=field.id,
                value=value,
                display_order=index,
                is_active=True,
            )
        )

    db_session.add(
        PropertyTypeField(
            property_type_id=property_type.id,
            field_id=field.id,
            is_required=required,
            display_order=0,
            is_active=True,
        )
    )
    db_session.flush()
    return field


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


def create_eligible_listing(db_session, lifecycle_status="approved_unpaid"):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    listing.lifecycle_status = lifecycle_status
    db_session.commit()
    return owner, property_type, area, listing


def create_submitted_revision(db_session, listing, owner):
    revision = create_listing_revision(db_session, listing.id, owner.id)
    return submit_listing_revision(
        db_session,
        listing.id,
        owner.id,
        revision.id,
    )


def test_create_listing_accepts_all_dynamic_field_types(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)

    create_dynamic_field(db_session, property_type, "description_extra", "text")
    create_dynamic_field(db_session, property_type, "bedrooms", "number")
    create_dynamic_field(
        db_session,
        property_type,
        "furnished",
        "boolean",
        options=("true", "false"),
    )
    create_dynamic_field(
        db_session,
        property_type,
        "floor_material",
        "select",
        options=("wood", "tile"),
    )

    values = {
        "description_extra": "Recently renovated",
        "bedrooms": 3,
        "furnished": True,
        "floor_material": "wood",
    }

    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area, dynamic_fields=values),
    )

    assert listing.dynamic_fields == values


@pytest.mark.parametrize(
    ("field_type", "value", "options"),
    [
        ("text", 123, ()),
        ("number", True, ()),
        ("number", float("inf"), ()),
        ("boolean", "true", ("true", "false")),
        ("select", "invalid", ("wood", "tile")),
    ],
)
def test_create_listing_rejects_invalid_dynamic_field_values(
    db_session,
    field_type,
    value,
    options,
):
    owner, property_type, area = create_listing_dependencies(db_session)
    create_dynamic_field(
        db_session,
        property_type,
        "test_field",
        field_type,
        options=options,
    )

    with pytest.raises(InvalidDynamicFieldValuesError):
        create_listing(
            db_session,
            owner.id,
            create_listing_data(
                property_type,
                area,
                dynamic_fields={"test_field": value},
            ),
        )


@pytest.mark.parametrize(
    "field",
    ["title", "description", "location_detail"],
)
def test_create_listing_rejects_phone_numbers_in_public_text(db_session, field):
    owner, property_type, area = create_listing_dependencies(db_session)

    with pytest.raises(
        InvalidDynamicFieldValuesError,
        match="Phone-number-like contact details",
    ):
        create_listing(
            db_session,
            owner.id,
            create_listing_data(
                property_type,
                area,
                **{field: "Call me at 0911000001"},
            ),
        )


def test_create_listing_rejects_phone_numbers_in_dynamic_text_fields(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)
    create_dynamic_field(db_session, property_type, "extra_info", "text")

    with pytest.raises(
        InvalidDynamicFieldValuesError,
        match="Phone-number-like contact details",
    ):
        create_listing(
            db_session,
            owner.id,
            create_listing_data(
                property_type,
                area,
                dynamic_fields={"extra_info": "Call 0911000001"},
            ),
        )


@pytest.mark.parametrize(
    "field",
    ["title", "description", "location_detail"],
)
def test_update_listing_rejects_phone_numbers_in_public_text(db_session, field):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    original_value = getattr(listing, field)

    with pytest.raises(
        InvalidDynamicFieldValuesError,
        match="Phone-number-like contact details",
    ):
        update_listing(
            db_session,
            listing.id,
            owner.id,
            ListingUpdate(**{field: "Call me at 0911000001"}),
        )

    db_session.refresh(listing)
    assert getattr(listing, field) == original_value


def test_submit_listing_rejects_phone_numbers_in_existing_public_text(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    listing.description = "Call me at 0911000001"
    db_session.commit()
    add_listing_photos(db_session, listing, settings.MIN_PHOTOS_PER_LISTING)

    with pytest.raises(
        InvalidDynamicFieldValuesError,
        match="Phone-number-like contact details",
    ):
        submit_listing_for_review(db_session, listing.id, owner.id)

    db_session.refresh(listing)
    assert listing.lifecycle_status == "draft"


def test_update_listing_revision_rejects_phone_numbers_in_public_text(db_session):
    owner, _, _, listing = create_eligible_listing(db_session)
    revision = create_listing_revision(db_session, listing.id, owner.id)

    with pytest.raises(
        InvalidDynamicFieldValuesError,
        match="Phone-number-like contact details",
    ):
        update_listing_revision(
            db_session,
            listing.id,
            owner.id,
            revision.id,
            ListingUpdate(description="Call me at 0911000001"),
        )

    db_session.refresh(revision)
    assert revision.proposed_snapshot["description"] == "Spacious property."


def test_create_listing_rejects_unknown_dynamic_field(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)

    with pytest.raises(
        InvalidDynamicFieldValuesError,
        match="Unknown, inactive, or unassigned fields",
    ):
        create_listing(
            db_session,
            owner.id,
            create_listing_data(
                property_type,
                area,
                dynamic_fields={"unknown_field": "value"},
            ),
        )


def test_update_listing_rejects_invalid_dynamic_field_values(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)
    create_dynamic_field(db_session, property_type, "bedrooms", "number")

    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )

    with pytest.raises(InvalidDynamicFieldValuesError):
        update_listing(
            db_session,
            listing.id,
            owner.id,
            ListingUpdate(dynamic_fields={"bedrooms": True}),
        )


def test_submit_listing_rejects_missing_required_dynamic_fields(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)
    create_dynamic_field(
        db_session,
        property_type,
        "bedrooms",
        "number",
        required=True,
    )

    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    add_listing_photos(db_session, listing, settings.MIN_PHOTOS_PER_LISTING)

    with pytest.raises(
        InvalidDynamicFieldValuesError,
        match="Required fields are missing or empty",
    ):
        submit_listing_for_review(db_session, listing.id, owner.id)

    db_session.refresh(listing)
    assert listing.lifecycle_status == "draft"


def test_submit_listing_accepts_valid_required_dynamic_fields(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)
    create_dynamic_field(
        db_session,
        property_type,
        "bedrooms",
        "number",
        required=True,
    )

    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(
            property_type,
            area,
            dynamic_fields={"bedrooms": 3},
        ),
    )
    add_listing_photos(db_session, listing, settings.MIN_PHOTOS_PER_LISTING)

    submitted = submit_listing_for_review(db_session, listing.id, owner.id)

    assert submitted.lifecycle_status == "pending_review"
    assert submitted.dynamic_fields == {"bedrooms": 3}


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
    assert listing.title == "Spacious property"
    assert listing.description_locale == "en"
    assert listing.rent_amount == Decimal("15000.00")
    assert listing.rent_period == "monthly"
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
            title="Updated title",
            description_locale="am",
            rent_amount=Decimal("18000.00"),
            rent_period="weekly",
            location_detail="  Near the park  ",
        ),
    )

    assert updated.title == "Updated title"
    assert updated.description_locale == "am"
    assert updated.rent_amount == Decimal("18000.00")
    assert updated.rent_period == "weekly"
    assert updated.location_detail == "Near the park"
    assert updated.description == "Spacious property."
    assert updated.property_type_id == property_type.id
    assert updated.area_id == area.id
    revision = db_session.scalar(select(ListingRevision))
    assert revision is not None
    assert revision.proposed_snapshot["title"] == "Updated title"
    assert revision.proposed_snapshot["description_locale"] == "am"
    assert revision.proposed_snapshot["rent_period"] == "weekly"


@pytest.mark.parametrize(
    ("initial_status", "target_status"),
    [
        (initial, target)
        for initial in ("available", "rented", "unavailable")
        for target in ("available", "rented", "unavailable")
    ],
)
def test_update_listing_availability_transitions_preserve_publication_metadata(
    db_session,
    initial_status,
    target_status,
):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    now = datetime.now(UTC)
    previous_rented_at = now - timedelta(days=2) if initial_status == "rented" else None
    listing.lifecycle_status = "published"
    listing.availability_status = initial_status
    listing.rented_at = previous_rented_at
    listing.expires_at = now + timedelta(days=14)
    listing.hold_expires_at = now + timedelta(hours=1)
    db_session.commit()
    original_expiry = listing.expires_at
    original_hold = listing.hold_expires_at
    before_update = datetime.now(UTC)

    if initial_status == "rented" and target_status == "available":
        with pytest.raises(ListingAvailabilityStateConflictError):
            update_listing_availability(db_session, listing.id, owner.id, target_status)
        db_session.refresh(listing)
        assert listing.availability_status == "rented"
        assert listing.rented_at.replace(tzinfo=UTC) == previous_rented_at
        return

    updated = update_listing_availability(
        db_session,
        listing.id,
        owner.id,
        target_status,
    )
    after_update = datetime.now(UTC)

    assert updated.availability_status == target_status
    assert updated.lifecycle_status == "published"
    assert updated.expires_at.replace(tzinfo=UTC) == original_expiry
    assert updated.hold_expires_at.replace(tzinfo=UTC) == original_hold

    if previous_rented_at is not None:
        assert updated.rented_at.replace(tzinfo=UTC) == previous_rented_at
    elif target_status == "rented" and initial_status != "rented":
        assert before_update <= updated.rented_at.replace(tzinfo=UTC) <= after_update
    else:
        assert updated.rented_at is None


def test_rented_listing_cannot_be_reactivated_through_unavailable(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session, owner.id, create_listing_data(property_type, area)
    )
    listing.lifecycle_status = "published"
    db_session.commit()

    def set_availability(status):
        return update_listing_availability(db_session, listing.id, owner.id, status)

    rented_at = set_availability("rented").rented_at
    assert set_availability("unavailable").rented_at == rented_at

    with pytest.raises(ListingAvailabilityStateConflictError):
        set_availability("available")

    db_session.refresh(listing)
    assert listing.availability_status == "unavailable"
    assert set_availability("rented").rented_at == rented_at


@pytest.mark.parametrize(
    "lifecycle_status",
    ["draft", "pending_review", "approved_unpaid", "expired", "archived"],
)
def test_update_listing_availability_rejects_non_published_listings(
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

    with pytest.raises(ListingAvailabilityStateConflictError):
        update_listing_availability(
            db_session,
            listing.id,
            owner.id,
            "rented",
        )

    db_session.refresh(listing)
    assert listing.lifecycle_status == lifecycle_status
    assert listing.availability_status == "available"
    assert listing.rented_at is None


def test_update_listing_availability_hides_another_owners_listing(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    listing.lifecycle_status = "published"
    other_owner = User(
        full_name="Other Owner",
        phone_number="+251911000099",
        password_hash="test-password-hash",
    )
    db_session.add(other_owner)
    db_session.commit()

    with pytest.raises(ListingNotFoundError):
        update_listing_availability(
            db_session,
            listing.id,
            other_owner.id,
            "rented",
        )

    db_session.refresh(listing)
    assert listing.availability_status == "available"
    assert listing.rented_at is None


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
    assert submitted.content_version == 1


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


@pytest.mark.parametrize(
    ("inactive_target", "expected_error"),
    [
        ("property_type", InvalidPropertyTypeError),
        ("category", InvalidPropertyTypeError),
        ("area", InvalidAreaError),
        ("neighborhood", InvalidAreaError),
        ("town", InvalidAreaError),
        ("rental_period", InvalidRentalPeriodError),
    ],
)
def test_submit_listing_rejects_inactive_saved_dependencies(
    db_session,
    inactive_target,
    expected_error,
):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )

    if inactive_target == "property_type":
        property_type.is_active = False
    elif inactive_target == "category":
        property_type.category.is_active = False
    elif inactive_target == "area":
        area.is_active = False
    elif inactive_target == "neighborhood":
        area.neighborhood.is_active = False
    elif inactive_target == "town":
        area.neighborhood.town.is_active = False
    else:
        period = db_session.scalar(
            select(PropertyTypeRentalPeriod).where(
                PropertyTypeRentalPeriod.property_type_id == property_type.id,
                PropertyTypeRentalPeriod.period == listing.rent_period,
            )
        )
        period.is_active = False

    db_session.flush()

    with pytest.raises(expected_error):
        submit_listing_for_review(db_session, listing.id, owner.id)

    db_session.refresh(listing)
    assert listing.lifecycle_status == "draft"


def test_submit_listing_rejects_seating_capacity_for_non_halls_category(
    db_session,
):
    owner, property_type, area = create_listing_dependencies(
        db_session,
        category_slug="halls",
    )
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(
            property_type,
            area,
            seating_capacity=100,
        ),
    )

    property_type.category.slug = "residential"
    db_session.flush()

    with pytest.raises(
        InvalidSeatingCapacityError,
        match="Seating capacity is only allowed for halls",
    ):
        submit_listing_for_review(db_session, listing.id, owner.id)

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


def test_approve_listing_without_fee_plan_remains_approved_unpaid(db_session):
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
    assert approved.content_version == 1
    assert approved.expires_at is None
    assert approved.latest_review_decision == "approved"
    assert approved.rejection_reason is None
    assert review is not None
    assert review.admin_id == admin.id
    assert review.decision == "approved"
    assert review.reason is None


def test_approve_listing_publishes_with_zero_global_fee_plan(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    listing.lifecycle_status = "pending_review"
    db_session.commit()

    create_listing_fee_plan(
        db_session,
        owner,
        property_type,
        amount="0.00",
        validity_days=45,
    )
    admin = create_review_admin(db_session)

    before = datetime.now(UTC)
    approved = approve_listing(db_session, listing.id, admin.id)
    after = datetime.now(UTC)

    expires_at = approved.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)

    assert approved.lifecycle_status == "published"
    assert before + timedelta(days=45) <= expires_at
    assert expires_at <= after + timedelta(days=45)
    assert approved.latest_review_decision == "approved"


def test_approve_listing_uses_zero_fee_town_plan_over_global_plan(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    listing.lifecycle_status = "pending_review"
    db_session.commit()

    town_id = db_session.scalar(
        select(Town.id)
        .select_from(Area)
        .join(Neighborhood, Area.neighborhood_id == Neighborhood.id)
        .join(Town, Neighborhood.town_id == Town.id)
        .where(Area.id == area.id)
    )

    create_listing_fee_plan(
        db_session,
        owner,
        property_type,
        amount="100.00",
        validity_days=30,
    )
    create_listing_fee_plan(
        db_session,
        owner,
        property_type,
        amount="0.00",
        validity_days=60,
        town_id=town_id,
    )
    admin = create_review_admin(db_session)

    before = datetime.now(UTC)
    approved = approve_listing(db_session, listing.id, admin.id)
    after = datetime.now(UTC)

    expires_at = approved.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)

    assert approved.lifecycle_status == "published"
    assert before + timedelta(days=60) <= expires_at
    assert expires_at <= after + timedelta(days=60)


def test_approve_listing_does_not_use_zero_global_plan_when_town_fee_is_positive(
    db_session,
):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    listing.lifecycle_status = "pending_review"
    db_session.commit()

    town_id = db_session.scalar(
        select(Town.id)
        .select_from(Area)
        .join(Neighborhood, Area.neighborhood_id == Neighborhood.id)
        .join(Town, Neighborhood.town_id == Town.id)
        .where(Area.id == area.id)
    )

    create_listing_fee_plan(
        db_session,
        owner,
        property_type,
        amount="0.00",
        validity_days=30,
    )
    create_listing_fee_plan(
        db_session,
        owner,
        property_type,
        amount="100.00",
        validity_days=60,
        town_id=town_id,
    )
    admin = create_review_admin(db_session)

    approved = approve_listing(db_session, listing.id, admin.id)

    assert approved.lifecycle_status == "approved_unpaid"
    assert approved.expires_at is None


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


@pytest.mark.parametrize("lifecycle_status", ["approved_unpaid", "published"])
def test_create_listing_revision_captures_json_safe_snapshots(
    db_session,
    lifecycle_status,
):
    owner, property_type, area, listing = create_eligible_listing(
        db_session,
        lifecycle_status,
    )
    listing.size_sqm = Decimal("90.50")
    listing.location_detail = "Near town"
    db_session.commit()

    revision = create_listing_revision(db_session, listing.id, owner.id)

    expected_snapshot = {
        "property_type_id": str(property_type.id),
        "area_id": str(area.id),
        "title": "Spacious property",
        "description_locale": "en",
        "rent_amount": "15000.00",
        "rent_period": "monthly",
        "size_sqm": "90.50",
        "seating_capacity": None,
        "description": "Spacious property.",
        "location_detail": "Near town",
        "dynamic_fields": {},
    }
    assert revision.revision_number == 1
    assert revision.status == "draft"
    assert revision.base_listing_version == listing.content_version
    assert revision.base_snapshot == expected_snapshot
    assert revision.proposed_snapshot == expected_snapshot


@pytest.mark.parametrize(
    "lifecycle_status",
    ["draft", "pending_review", "rejected", "expired", "archived"],
)
def test_create_listing_revision_rejects_ineligible_listing_states(
    db_session,
    lifecycle_status,
):
    owner, _, _, listing = create_eligible_listing(
        db_session,
        lifecycle_status,
    )

    with pytest.raises(ListingRevisionStateConflictError):
        create_listing_revision(db_session, listing.id, owner.id)

    assert db_session.scalars(select(ListingRevision)).all() == []


def test_create_listing_revision_hides_unknown_and_other_owner_listings(
    db_session,
):
    owner, _, _, listing = create_eligible_listing(db_session)

    with pytest.raises(ListingNotFoundError):
        create_listing_revision(db_session, listing.id, uuid.uuid4())
    with pytest.raises(ListingNotFoundError):
        create_listing_revision(db_session, uuid.uuid4(), owner.id)


def test_create_listing_revision_preserves_correction_lineage(db_session):
    owner, _, _, listing = create_eligible_listing(db_session, "published")
    admin = create_review_admin(db_session)
    rejected_revision = ListingRevision(
        listing_id=listing.id,
        revision_number=1,
        created_by_id=owner.id,
        status="rejected",
        base_listing_version=listing.content_version,
        base_snapshot={
            "property_type_id": str(listing.property_type_id),
            "area_id": str(listing.area_id),
            "title": "Spacious property",
            "description_locale": "om",
            "rent_amount": "15000.00",
            "rent_period": "monthly",
            "size_sqm": None,
            "seating_capacity": None,
            "description": "Spacious property.",
            "location_detail": None,
            "dynamic_fields": {},
        },
        proposed_snapshot={
            "property_type_id": str(listing.property_type_id),
            "area_id": str(listing.area_id),
            "title": "Proposed description.",
            "description_locale": "om",
            "rent_amount": "17500.00",
            "rent_period": "monthly",
            "size_sqm": None,
            "seating_capacity": None,
            "description": "Proposed description.",
            "location_detail": "Near the station",
            "dynamic_fields": {},
        },
    )
    db_session.add(rejected_revision)
    db_session.flush()
    rejected_review = ListingRevisionReview(
        revision_id=rejected_revision.id,
        admin_id=admin.id,
        decision="rejected",
        reason="Please clarify the location.",
    )
    db_session.add(rejected_review)
    db_session.commit()
    original_proposal = rejected_revision.proposed_snapshot.copy()

    correction = create_listing_revision(
        db_session,
        listing.id,
        owner.id,
        based_on_revision_id=rejected_revision.id,
    )

    assert correction.revision_number == 2
    assert correction.supersedes_revision_id == rejected_revision.id
    assert correction.base_snapshot["rent_amount"] == "15000.00"
    assert correction.proposed_snapshot == original_proposal
    assert db_session.get(ListingRevision, rejected_revision.id).status == "rejected"
    assert db_session.get(ListingRevisionReview, rejected_review.id) is not None


def test_create_listing_revision_rejects_cross_listing_correction(db_session):
    owner, property_type, area, listing = create_eligible_listing(db_session)
    other_listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    other_listing.lifecycle_status = "approved_unpaid"
    rejected_revision = ListingRevision(
        listing_id=other_listing.id,
        revision_number=1,
        created_by_id=owner.id,
        status="rejected",
        base_listing_version=other_listing.content_version,
        base_snapshot=_listing_snapshot_for_test(other_listing),
        proposed_snapshot=_listing_snapshot_for_test(other_listing),
    )
    db_session.add(rejected_revision)
    db_session.commit()

    with pytest.raises(ListingRevisionNotFoundError):
        create_listing_revision(
            db_session,
            listing.id,
            owner.id,
            based_on_revision_id=rejected_revision.id,
        )


def test_create_listing_revision_reports_active_revision_conflict(db_session):
    owner, _, _, listing = create_eligible_listing(db_session)
    create_listing_revision(db_session, listing.id, owner.id)

    with pytest.raises(ListingRevisionConflictError):
        create_listing_revision(db_session, listing.id, owner.id)


def test_get_listing_id_for_revision_returns_listing_id(db_session):
    owner, _, _, listing = create_eligible_listing(db_session)
    revision = create_listing_revision(db_session, listing.id, owner.id)

    assert get_listing_id_for_revision(db_session, revision.id) == listing.id


def test_get_listing_id_for_unknown_revision_raises_not_found(db_session):
    with pytest.raises(ListingRevisionNotFoundError):
        get_listing_id_for_revision(db_session, uuid.uuid4())


def _listing_snapshot_for_test(listing):
    return {
        "property_type_id": str(listing.property_type_id),
        "area_id": str(listing.area_id),
        "title": listing.title,
        "description_locale": listing.description_locale,
        "rent_amount": str(listing.rent_amount),
        "rent_period": listing.rent_period,
        "size_sqm": None if listing.size_sqm is None else str(listing.size_sqm),
        "seating_capacity": listing.seating_capacity,
        "description": listing.description,
        "location_detail": listing.location_detail,
        "dynamic_fields": listing.dynamic_fields or {},
    }


def test_update_listing_revision_merges_partial_data_without_live_changes(
    db_session,
):
    owner, _, _, listing = create_eligible_listing(db_session)
    revision = create_listing_revision(db_session, listing.id, owner.id)

    updated = update_listing_revision(
        db_session,
        listing.id,
        owner.id,
        revision.id,
        ListingUpdate(
            rent_amount=Decimal("18000.00"),
            location_detail="  Near the park  ",
        ),
    )

    assert updated.proposed_snapshot["rent_amount"] == "18000.00"
    assert updated.proposed_snapshot["location_detail"] == "Near the park"
    assert updated.proposed_snapshot["description"] == "Spacious property."
    db_session.refresh(listing)
    assert listing.rent_amount == Decimal("15000.00")
    assert listing.location_detail is None
    assert listing.content_version == 1


def test_update_listing_revision_validates_full_proposal(db_session):
    owner, _, _, listing = create_eligible_listing(db_session)
    revision = create_listing_revision(db_session, listing.id, owner.id)

    with pytest.raises(InvalidSeatingCapacityError):
        update_listing_revision(
            db_session,
            listing.id,
            owner.id,
            revision.id,
            ListingUpdate(seating_capacity=10),
        )
    with pytest.raises(InvalidAreaError):
        update_listing_revision(
            db_session,
            listing.id,
            owner.id,
            revision.id,
            ListingUpdate(area_id=uuid.uuid4()),
        )

    db_session.refresh(revision)
    assert revision.proposed_snapshot["seating_capacity"] is None


def test_update_listing_revision_checks_ownership_lineage_and_draft_state(
    db_session,
):
    owner, property_type, area, listing = create_eligible_listing(db_session)
    other_listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    other_listing.lifecycle_status = "approved_unpaid"
    db_session.commit()
    revision = create_listing_revision(db_session, listing.id, owner.id)

    with pytest.raises(ListingNotFoundError):
        update_listing_revision(
            db_session,
            listing.id,
            uuid.uuid4(),
            revision.id,
            ListingUpdate(description="Changed"),
        )
    with pytest.raises(ListingRevisionNotFoundError):
        update_listing_revision(
            db_session,
            other_listing.id,
            owner.id,
            revision.id,
            ListingUpdate(description="Changed"),
        )

    revision.status = "rejected"
    db_session.commit()
    with pytest.raises(ListingRevisionStateConflictError):
        update_listing_revision(
            db_session,
            listing.id,
            owner.id,
            revision.id,
            ListingUpdate(description="Changed"),
        )


@pytest.mark.parametrize("operation", ["update", "submit", "approve", "reject"])
def test_listing_revision_operations_reject_cross_listing_revision_ids(
    db_session,
    operation,
):
    owner, property_type, area, listing = create_eligible_listing(db_session)
    other_listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    other_listing.lifecycle_status = "approved_unpaid"
    db_session.commit()
    revision = create_listing_revision(db_session, listing.id, owner.id)
    admin = create_review_admin(db_session)
    if operation in {"approve", "reject"}:
        submit_listing_revision(db_session, listing.id, owner.id, revision.id)

    with pytest.raises(ListingRevisionNotFoundError):
        if operation == "update":
            update_listing_revision(
                db_session,
                other_listing.id,
                owner.id,
                revision.id,
                ListingUpdate(description="Changed"),
            )
        elif operation == "submit":
            submit_listing_revision(
                db_session,
                other_listing.id,
                owner.id,
                revision.id,
            )
        elif operation == "approve":
            approve_listing_revision(
                db_session,
                other_listing.id,
                revision.id,
                admin.id,
            )
        else:
            reject_listing_revision(
                db_session,
                other_listing.id,
                revision.id,
                admin.id,
                "Please revise the details.",
            )

    db_session.refresh(revision)
    assert revision.status == (
        "pending_review" if operation in {"approve", "reject"} else "draft"
    )


def test_update_listing_revision_rejects_empty_and_allows_noop_patch(db_session):
    owner, _, _, listing = create_eligible_listing(db_session)
    revision = create_listing_revision(db_session, listing.id, owner.id)

    with pytest.raises(ValueError, match="At least one field"):
        ListingUpdate()

    unchanged = update_listing_revision(
        db_session,
        listing.id,
        owner.id,
        revision.id,
        ListingUpdate(description="Spacious property."),
    )

    assert unchanged.proposed_snapshot["description"] == "Spacious property."
    assert unchanged.status == "draft"


def test_submit_listing_revision_rejects_missing_required_dynamic_fields(
    db_session,
):
    owner, property_type, area = create_listing_dependencies(db_session)
    create_dynamic_field(
        db_session,
        property_type,
        "bedrooms",
        "number",
        required=True,
    )

    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(
            property_type,
            area,
            dynamic_fields={"bedrooms": 3},
        ),
    )
    listing.lifecycle_status = "approved_unpaid"
    db_session.commit()

    revision = create_listing_revision(db_session, listing.id, owner.id)

    update_listing_revision(
        db_session,
        listing.id,
        owner.id,
        revision.id,
        ListingUpdate(dynamic_fields={}),
    )

    with pytest.raises(
        InvalidDynamicFieldValuesError,
        match="Required fields are missing or empty",
    ):
        submit_listing_revision(
            db_session,
            listing.id,
            owner.id,
            revision.id,
        )

    db_session.refresh(revision)
    assert revision.status == "draft"


def test_listing_revision_preserves_dynamic_fields_through_approval(
    db_session,
):
    owner, property_type, area = create_listing_dependencies(db_session)
    create_dynamic_field(
        db_session,
        property_type,
        "floor_material",
        "select",
        options=("wood", "tile"),
    )

    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(
            property_type,
            area,
            dynamic_fields={"floor_material": "wood"},
        ),
    )
    listing.lifecycle_status = "approved_unpaid"
    db_session.commit()

    revision = create_listing_revision(db_session, listing.id, owner.id)

    updated_revision = update_listing_revision(
        db_session,
        listing.id,
        owner.id,
        revision.id,
        ListingUpdate(title="Updated property title"),
    )

    assert updated_revision.proposed_snapshot["dynamic_fields"] == {
        "floor_material": "wood"
    }

    submit_listing_revision(
        db_session,
        listing.id,
        owner.id,
        revision.id,
    )

    admin = create_review_admin(db_session)
    approved = approve_listing_revision(
        db_session,
        listing.id,
        revision.id,
        admin.id,
    )

    db_session.refresh(listing)

    assert approved.status == "applied"
    assert listing.dynamic_fields == {"floor_material": "wood"}
    assert approved.proposed_snapshot["dynamic_fields"] == {"floor_material": "wood"}


def test_update_listing_revision_rejects_invalid_dynamic_field_values(
    db_session,
):
    owner, property_type, area = create_listing_dependencies(db_session)
    create_dynamic_field(db_session, property_type, "bedrooms", "number")

    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )
    listing.lifecycle_status = "approved_unpaid"
    db_session.commit()

    revision = create_listing_revision(db_session, listing.id, owner.id)
    original_snapshot = revision.proposed_snapshot.copy()

    with pytest.raises(InvalidDynamicFieldValuesError):
        update_listing_revision(
            db_session,
            listing.id,
            owner.id,
            revision.id,
            ListingUpdate(dynamic_fields={"bedrooms": True}),
        )

    db_session.refresh(revision)
    assert revision.proposed_snapshot == original_snapshot
    assert revision.status == "draft"


def test_approve_listing_revision_rejects_newly_inactive_dynamic_option(
    db_session,
):
    owner, property_type, area = create_listing_dependencies(db_session)
    field = create_dynamic_field(
        db_session,
        property_type,
        "floor_material",
        "select",
        options=("wood", "tile"),
    )

    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(
            property_type,
            area,
            dynamic_fields={"floor_material": "wood"},
        ),
    )
    listing.lifecycle_status = "approved_unpaid"
    db_session.commit()

    revision = create_listing_revision(db_session, listing.id, owner.id)

    update_listing_revision(
        db_session,
        listing.id,
        owner.id,
        revision.id,
        ListingUpdate(title="Updated property title"),
    )

    submit_listing_revision(
        db_session,
        listing.id,
        owner.id,
        revision.id,
    )

    option = db_session.scalar(
        select(PropertyFieldOption).where(
            PropertyFieldOption.field_id == field.id,
            PropertyFieldOption.value == "wood",
        )
    )
    option.is_active = False
    db_session.flush()

    admin = create_review_admin(db_session)

    with pytest.raises(InvalidDynamicFieldValuesError):
        approve_listing_revision(
            db_session,
            listing.id,
            revision.id,
            admin.id,
        )

    db_session.refresh(revision)
    db_session.refresh(listing)

    assert revision.status == "pending_review"
    assert listing.dynamic_fields == {"floor_material": "wood"}


def test_submit_listing_revision_sets_status_and_prevents_resubmission(db_session):
    owner, _, _, listing = create_eligible_listing(db_session)
    revision = create_listing_revision(db_session, listing.id, owner.id)

    submitted = submit_listing_revision(
        db_session,
        listing.id,
        owner.id,
        revision.id,
    )
    assert submitted.status == "pending_review"
    assert submitted.submitted_at is not None
    assert listing.lifecycle_status == "approved_unpaid"
    assert listing.content_version == 1

    with pytest.raises(ListingRevisionStateConflictError):
        submit_listing_revision(db_session, listing.id, owner.id, revision.id)


def test_submit_listing_revision_rejects_stale_base_version(db_session):
    owner, _, _, listing = create_eligible_listing(db_session)
    revision = create_listing_revision(db_session, listing.id, owner.id)
    listing.content_version += 1
    db_session.commit()

    with pytest.raises(ListingRevisionConflictError):
        submit_listing_revision(db_session, listing.id, owner.id, revision.id)


def test_approve_listing_revision_applies_only_revision_fields(db_session):
    owner, _, _, listing = create_eligible_listing(db_session, "published")
    listing.availability_status = "rented"
    listing.expires_at = datetime.now(UTC) + timedelta(days=14)
    listing.hold_expires_at = datetime.now(UTC) + timedelta(hours=1)
    listing.rented_at = datetime.now(UTC) - timedelta(days=2)
    db_session.commit()
    original_metadata = (
        listing.lifecycle_status,
        listing.availability_status,
        listing.expires_at,
        listing.hold_expires_at,
        listing.rented_at,
    )
    revision = create_listing_revision(db_session, listing.id, owner.id)
    revision = update_listing_revision(
        db_session,
        listing.id,
        owner.id,
        revision.id,
        ListingUpdate(
            rent_amount=Decimal("22000.00"),
            size_sqm=Decimal("110.25"),
            description="Revised property.",
            location_detail="Near the park",
        ),
    )
    submit_listing_revision(db_session, listing.id, owner.id, revision.id)
    admin = create_review_admin(db_session)

    approved = approve_listing_revision(
        db_session,
        listing.id,
        revision.id,
        admin.id,
    )
    db_session.refresh(listing)
    review = db_session.scalar(
        select(ListingRevisionReview).where(
            ListingRevisionReview.revision_id == revision.id
        )
    )

    assert approved.status == "applied"
    assert approved.decided_at is not None
    assert listing.content_version == 2
    assert _listing_snapshot_for_test(listing) == approved.proposed_snapshot
    assert listing.lifecycle_status == original_metadata[0]
    assert listing.availability_status == original_metadata[1]
    assert listing.expires_at.replace(tzinfo=UTC) == original_metadata[2]
    assert listing.hold_expires_at.replace(tzinfo=UTC) == original_metadata[3]
    assert listing.rented_at.replace(tzinfo=UTC) == original_metadata[4]
    assert review is not None
    assert review.admin_id == admin.id
    assert review.decision == "approved"
    assert review.reason is None


def test_reject_listing_revision_preserves_listing_and_normalizes_reason(
    db_session,
):
    owner, _, _, listing = create_eligible_listing(db_session)
    submitted = create_submitted_revision(db_session, listing, owner)
    admin = create_review_admin(db_session)
    listing_snapshot = _listing_snapshot_for_test(listing)
    content_version = listing.content_version

    rejected = reject_listing_revision(
        db_session,
        listing.id,
        submitted.id,
        admin.id,
        "  Please update the description.  ",
    )

    assert rejected.status == "rejected"
    assert rejected.decided_at is not None
    db_session.refresh(listing)
    assert _listing_snapshot_for_test(listing) == listing_snapshot
    assert listing.content_version == content_version
    review = db_session.scalar(
        select(ListingRevisionReview).where(
            ListingRevisionReview.revision_id == submitted.id
        )
    )
    assert review is not None
    assert review.reason == "Please update the description."


@pytest.mark.parametrize("reason", ["   ", "x" * 1001])
def test_reject_listing_revision_validates_reason(db_session, reason):
    owner, _, _, listing = create_eligible_listing(db_session)
    revision = create_submitted_revision(db_session, listing, owner)

    with pytest.raises(InvalidListingRevisionReviewReasonError):
        reject_listing_revision(
            db_session,
            listing.id,
            revision.id,
            uuid.uuid4(),
            reason,
        )

    db_session.refresh(revision)
    assert revision.status == "pending_review"
    assert db_session.scalars(select(ListingRevisionReview)).all() == []


def test_approve_listing_revision_commits_stale_state(db_session):
    owner, _, _, listing = create_eligible_listing(db_session)
    revision = create_submitted_revision(db_session, listing, owner)
    admin = create_review_admin(db_session)
    listing.content_version += 1
    db_session.commit()

    result = approve_listing_revision(
        db_session,
        listing.id,
        revision.id,
        admin.id,
    )
    db_session.expire_all()
    stale_revision = db_session.get(ListingRevision, revision.id)

    assert result.status == "stale"
    assert stale_revision is not None
    assert stale_revision.status == "stale"
    assert stale_revision.stale_at is not None
    assert stale_revision.stale_reason
    assert db_session.scalars(select(ListingRevisionReview)).all() == []


def test_revision_review_history_is_preserved(db_session):
    owner, _, _, listing = create_eligible_listing(db_session)
    admin = create_review_admin(db_session)
    first_revision = create_submitted_revision(db_session, listing, owner)
    reject_listing_revision(
        db_session,
        listing.id,
        first_revision.id,
        admin.id,
        "Please revise the details.",
    )
    first_review = db_session.scalar(
        select(ListingRevisionReview).where(
            ListingRevisionReview.revision_id == first_revision.id
        )
    )
    correction = create_listing_revision(
        db_session,
        listing.id,
        owner.id,
        based_on_revision_id=first_revision.id,
    )
    submit_listing_revision(db_session, listing.id, owner.id, correction.id)
    approve_listing_revision(db_session, listing.id, correction.id, admin.id)
    reviews = db_session.scalars(
        select(ListingRevisionReview).order_by(ListingRevisionReview.created_at)
    ).all()

    assert first_review is not None
    assert db_session.get(ListingRevisionReview, first_review.id) is not None
    assert len(reviews) == 2
    assert {review.decision for review in reviews} == {"approved", "rejected"}


@pytest.mark.parametrize(
    "operation",
    ["create", "update", "submit", "approve", "reject"],
)
def test_listing_revision_operations_roll_back_on_database_failure(
    db_session,
    monkeypatch,
    operation,
):
    owner, _, _, listing = create_eligible_listing(db_session)
    revision = None
    if operation != "create":
        revision = create_listing_revision(db_session, listing.id, owner.id)
    admin = create_review_admin(db_session)
    if operation in {"approve", "reject"}:
        assert revision is not None
        submit_listing_revision(db_session, listing.id, owner.id, revision.id)
    original_proposal = (
        revision.proposed_snapshot.copy() if revision is not None else None
    )

    def fail_commit():
        raise RuntimeError("database commit failed")

    monkeypatch.setattr(db_session, "commit", fail_commit)

    with pytest.raises(RuntimeError, match="database commit failed"):
        if operation == "create":
            create_listing_revision(db_session, listing.id, owner.id)
        elif operation == "update":
            assert revision is not None
            update_listing_revision(
                db_session,
                listing.id,
                owner.id,
                revision.id,
                ListingUpdate(description="Changed description."),
            )
        elif operation == "submit":
            assert revision is not None
            submit_listing_revision(db_session, listing.id, owner.id, revision.id)
        elif operation == "approve":
            assert revision is not None
            approve_listing_revision(db_session, listing.id, revision.id, admin.id)
        else:
            assert revision is not None
            reject_listing_revision(
                db_session,
                listing.id,
                revision.id,
                admin.id,
                "Please revise the details.",
            )

    db_session.expire_all()
    persisted_revisions = db_session.scalars(select(ListingRevision)).all()
    if operation == "create":
        assert persisted_revisions == []
    else:
        assert revision is not None
        persisted_revision = db_session.get(ListingRevision, revision.id)
        assert persisted_revision is not None
        assert persisted_revision.status == (
            "pending_review" if operation in {"approve", "reject"} else "draft"
        )
        assert persisted_revision.proposed_snapshot == original_proposal
    assert len(persisted_revisions) == (0 if operation == "create" else 1)
    assert db_session.scalars(select(ListingRevisionReview)).all() == []
    assert db_session.get(Listing, listing.id).content_version == 1


@pytest.mark.parametrize("lifecycle_status", ["draft", "rejected"])
def test_direct_listing_content_updates_increment_version_and_record_history(
    db_session,
    lifecycle_status,
):
    owner, _, _, listing = create_eligible_listing(
        db_session,
        lifecycle_status,
    )
    before_snapshot = _listing_snapshot_for_test(listing)

    updated = update_listing(
        db_session,
        listing.id,
        owner.id,
        ListingUpdate(description="Directly revised description."),
    )
    history = db_session.scalar(
        select(ListingRevision).where(ListingRevision.listing_id == listing.id)
    )

    assert updated.content_version == 2
    assert history is not None
    assert history.status == "applied"
    assert history.base_listing_version == 1
    assert history.base_snapshot == before_snapshot
    assert history.proposed_snapshot["description"] == ("Directly revised description.")


def test_noop_direct_listing_update_does_not_increment_or_record_history(
    db_session,
):
    owner, _, _, listing = create_eligible_listing(db_session, "draft")

    updated = update_listing(
        db_session,
        listing.id,
        owner.id,
        ListingUpdate(description=listing.description),
    )

    assert updated.content_version == 1
    assert db_session.scalars(select(ListingRevision)).all() == []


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
        title="Spacious property",
        description_locale="en",
        rent_amount=Decimal("15000.00"),
        rent_period="monthly",
        description="Spacious property.",
    )

    with pytest.raises(InvalidPropertyTypeError):
        create_listing(db_session, user.id, data)


def test_create_listing_rejects_nonexistent_area(db_session):
    user, property_type, _ = create_listing_dependencies(db_session)

    data = ListingCreate(
        property_type_id=property_type.id,
        area_id=uuid.uuid4(),
        title="Spacious property",
        description_locale="en",
        rent_amount=Decimal("15000.00"),
        rent_period="monthly",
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
        "rent_amount": Decimal("15000.00"),
        "description": "Spacious property.",
        "lifecycle_status": "published",
        "availability_status": "available",
    }

    listing_data.update(overrides)

    listing = Listing(**listing_data)

    db_session.add(listing)
    db_session.flush()

    return listing


def add_listing_promotion(
    db_session,
    listing,
    user,
    promotion_type,
    promotion_plan,
    *,
    started_at,
    expires_at,
    status="active",
):
    order = PaymentOrder(
        listing_id=listing.id,
        user_id=user.id,
        purchase_type="listing_promotion",
        promotion_plan_id=promotion_plan.id,
        promotion_duration_days=promotion_plan.duration_days,
        plan_version=promotion_plan.version,
        amount=promotion_plan.amount,
        currency="ETB",
        status="paid",
        expires_at=expires_at,
    )
    db_session.add(order)
    db_session.flush()

    promotion = ListingPromotion(
        listing_id=listing.id,
        payment_order_id=order.id,
        promotion_type_id=promotion_type.id,
        promotion_plan_id=promotion_plan.id,
        plan_version=promotion_plan.version,
        duration_days=promotion_plan.duration_days,
        started_at=started_at,
        expires_at=expires_at,
        status=status,
    )
    db_session.add(promotion)
    db_session.flush()

    return promotion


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


def test_get_public_listings_prioritizes_active_promotions(db_session):
    user, property_type, area = create_public_listing_dependencies(db_session)
    now = datetime.now(UTC)

    promotion_type = PromotionType(
        code="featured",
        display_name="Featured",
        created_by=user.id,
    )
    db_session.add(promotion_type)
    db_session.flush()

    promotion_plan = PromotionPlan(
        promotion_type_id=promotion_type.id,
        version=1,
        duration_days=7,
        amount=Decimal("50.00"),
        currency="ETB",
        created_by=user.id,
    )
    db_session.add(promotion_plan)
    db_session.flush()

    older_promoted = create_public_listing(
        db_session,
        user,
        property_type,
        area,
        created_at=now - timedelta(days=3),
    )
    newer_promoted = create_public_listing(
        db_session,
        user,
        property_type,
        area,
        created_at=now - timedelta(days=2),
    )
    newer_unpromoted = create_public_listing(
        db_session,
        user,
        property_type,
        area,
        created_at=now - timedelta(days=1),
    )
    older_unpromoted = create_public_listing(
        db_session,
        user,
        property_type,
        area,
        created_at=now - timedelta(days=4),
    )

    for listing in (older_promoted, newer_promoted):
        add_listing_promotion(
            db_session,
            listing,
            user,
            promotion_type,
            promotion_plan,
            started_at=now - timedelta(days=1),
            expires_at=now + timedelta(days=6),
        )

    results = get_public_listings(db_session)

    assert [result.id for result in results] == [
        newer_promoted.id,
        older_promoted.id,
        newer_unpromoted.id,
        older_unpromoted.id,
    ]

    for result in results[:2]:
        assert result.is_promoted is True
        assert result.promotion is not None
        assert result.promotion.code == "featured"
        assert result.promotion.display_name == "Featured"
        assert result.promotion.expires_at.replace(tzinfo=UTC) == (
            now + timedelta(days=6)
        )
    for result in results[2:]:
        assert result.is_promoted is False
        assert result.promotion is None


def test_get_public_listings_does_not_prioritize_expired_promotions(
    db_session,
):
    user, property_type, area = create_public_listing_dependencies(db_session)
    now = datetime.now(UTC)

    promotion_type = PromotionType(
        code="featured",
        display_name="Featured",
        created_by=user.id,
    )
    db_session.add(promotion_type)
    db_session.flush()

    promotion_plan = PromotionPlan(
        promotion_type_id=promotion_type.id,
        version=1,
        duration_days=7,
        amount=Decimal("50.00"),
        currency="ETB",
        created_by=user.id,
    )
    db_session.add(promotion_plan)
    db_session.flush()

    promoted_but_expired = create_public_listing(
        db_session,
        user,
        property_type,
        area,
        created_at=now - timedelta(days=3),
    )
    newer_unpromoted = create_public_listing(
        db_session,
        user,
        property_type,
        area,
        created_at=now - timedelta(days=1),
    )

    add_listing_promotion(
        db_session,
        promoted_but_expired,
        user,
        promotion_type,
        promotion_plan,
        started_at=now - timedelta(days=10),
        expires_at=now - timedelta(days=3),
        status="active",
    )

    results = get_public_listings(db_session)

    assert [result.id for result in results] == [
        newer_unpromoted.id,
        promoted_but_expired.id,
    ]

    expired_result = next(
        result for result in results if result.id == promoted_but_expired.id
    )
    assert expired_result.is_promoted is False
    assert expired_result.promotion is None


def test_get_public_listings_orders_newest_first_within_promotion_groups(
    db_session,
):
    user, property_type, area = create_public_listing_dependencies(db_session)
    now = datetime.now(UTC)

    promotion_type = PromotionType(
        code="featured",
        display_name="Featured",
        created_by=user.id,
    )
    db_session.add(promotion_type)
    db_session.flush()

    promotion_plan = PromotionPlan(
        promotion_type_id=promotion_type.id,
        version=1,
        duration_days=7,
        amount=Decimal("50.00"),
        currency="ETB",
        created_by=user.id,
    )
    db_session.add(promotion_plan)
    db_session.flush()

    older_promoted = create_public_listing(
        db_session,
        user,
        property_type,
        area,
        created_at=now - timedelta(days=3),
    )
    newer_promoted = create_public_listing(
        db_session,
        user,
        property_type,
        area,
        created_at=now - timedelta(days=2),
    )
    older_unpromoted = create_public_listing(
        db_session,
        user,
        property_type,
        area,
        created_at=now - timedelta(days=4),
    )
    newer_unpromoted = create_public_listing(
        db_session,
        user,
        property_type,
        area,
        created_at=now - timedelta(days=1),
    )

    for listing in (older_promoted, newer_promoted):
        add_listing_promotion(
            db_session,
            listing,
            user,
            promotion_type,
            promotion_plan,
            started_at=now - timedelta(days=1),
            expires_at=now + timedelta(days=6),
        )

    results = get_public_listings(db_session)

    assert [result.id for result in results] == [
        newer_promoted.id,
        older_promoted.id,
        newer_unpromoted.id,
        older_unpromoted.id,
    ]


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
    assert result.rent_amount == Decimal("15000.00")
    assert [photo.id for photo in result.photos] == [photo.id for photo in photos]
    assert [photo.url for photo in result.photos] == [
        f"/listings/{listing.id}/photos/{photo.id}/file" for photo in photos
    ]


def test_get_public_listing_returns_active_promotion_metadata(db_session):
    user, property_type, area = create_public_listing_dependencies(db_session)
    now = datetime.now(UTC)

    listing = create_public_listing(
        db_session,
        user,
        property_type,
        area,
    )

    promotion_type = PromotionType(
        code="featured",
        display_name="Featured",
        created_by=user.id,
    )
    db_session.add(promotion_type)
    db_session.flush()

    promotion_plan = PromotionPlan(
        promotion_type_id=promotion_type.id,
        version=1,
        duration_days=7,
        amount=Decimal("50.00"),
        currency="ETB",
        created_by=user.id,
    )
    db_session.add(promotion_plan)
    db_session.flush()

    expires_at = now + timedelta(days=6)

    add_listing_promotion(
        db_session,
        listing,
        user,
        promotion_type,
        promotion_plan,
        started_at=now - timedelta(days=1),
        expires_at=expires_at,
    )

    result = get_public_listing(db_session, listing.id)

    assert result is not None
    assert result.id == listing.id
    assert result.is_promoted is True
    assert result.promotion is not None
    assert result.promotion.code == "featured"
    assert result.promotion.display_name == "Featured"
    assert result.promotion.expires_at.replace(tzinfo=UTC) == expires_at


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


def test_recently_rented_listings_excludes_expired_promotion_metadata(
    db_session,
):
    user, property_type, area = create_public_listing_dependencies(db_session)
    now = datetime.now(UTC)

    listing = create_public_listing(
        db_session,
        user,
        property_type,
        area,
        lifecycle_status="published",
        availability_status="rented",
        rented_at=now - timedelta(days=2),
    )

    promotion_type = PromotionType(
        code="featured",
        display_name="Featured",
        created_by=user.id,
    )
    db_session.add(promotion_type)
    db_session.flush()

    promotion_plan = PromotionPlan(
        promotion_type_id=promotion_type.id,
        version=1,
        duration_days=7,
        amount=Decimal("50.00"),
        currency="ETB",
        created_by=user.id,
    )
    db_session.add(promotion_plan)
    db_session.flush()

    add_listing_promotion(
        db_session,
        listing,
        user,
        promotion_type,
        promotion_plan,
        started_at=now - timedelta(days=10),
        expires_at=now - timedelta(days=3),
        status="active",
    )

    results = get_recently_rented_listings(db_session)

    result = next(item for item in results if item.id == listing.id)
    assert result.is_promoted is False
    assert result.promotion is None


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


def test_recently_rented_feed_filters_cutoff_future_and_orders_newest_first(
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(settings, "RECENTLY_RENTED_DISPLAY_DAYS", 30)
    user, property_type, area = create_public_listing_dependencies(db_session)
    now = datetime.now(UTC)
    oldest_recent = create_public_listing(
        db_session,
        user,
        property_type,
        area,
        availability_status="rented",
        rented_at=now - timedelta(days=30) + timedelta(seconds=5),
    )
    newest = create_public_listing(
        db_session,
        user,
        property_type,
        area,
        availability_status="rented",
        rented_at=now - timedelta(days=2),
    )
    create_public_listing(
        db_session,
        user,
        property_type,
        area,
        availability_status="rented",
        rented_at=now + timedelta(minutes=1),
    )
    create_public_listing(
        db_session,
        user,
        property_type,
        area,
        availability_status="rented",
        rented_at=now - timedelta(days=31),
    )
    create_public_listing(
        db_session,
        user,
        property_type,
        area,
        availability_status="unavailable",
        rented_at=now - timedelta(days=1),
    )
    available = create_public_listing(db_session, user, property_type, area)

    recently_rented = get_recently_rented_listings(db_session, "om")
    normal_browse = get_public_listings(db_session, "om")

    assert [listing.id for listing in recently_rented] == [
        newest.id,
        oldest_recent.id,
    ]
    assert [listing.id for listing in normal_browse] == [available.id]


def test_recently_rented_detail_and_photo_share_visibility_rules(
    db_session,
    monkeypatch,
):
    user, property_type, area = create_public_listing_dependencies(db_session)
    listing = create_public_listing(
        db_session,
        user,
        property_type,
        area,
        availability_status="rented",
        rented_at=datetime.now(UTC) - timedelta(days=1),
    )
    photo = add_listing_photos(db_session, listing, 1)[0]
    monkeypatch.setattr(
        "app.modules.listings.service.get_photo_media_type",
        lambda _content: "image/png",
    )
    storage = SimpleNamespace(read=lambda _storage_key: b"image")

    detail = get_public_listing(db_session, listing.id, "om")
    photo_content = get_listing_photo(
        db_session,
        listing.id,
        photo.id,
        None,
        storage,
    )

    assert detail is not None
    assert detail.availability_status == "rented"
    assert photo_content == (b"image", "image/png")

    listing.rented_at = datetime.now(UTC) - timedelta(
        days=settings.RECENTLY_RENTED_DISPLAY_DAYS + 1
    )
    db_session.commit()
    assert get_public_listing(db_session, listing.id, "om") is None
    with pytest.raises(ListingPhotoNotFoundError):
        get_listing_photo(
            db_session,
            listing.id,
            photo.id,
            None,
            storage,
        )


def _assert_rented_listing_visibility(db_session, monkeypatch, listing, visible):
    photo = add_listing_photos(db_session, listing, 1)[0]
    db_session.commit()
    monkeypatch.setattr(
        "app.modules.listings.service.get_photo_media_type",
        lambda _content: "image/png",
    )
    storage = SimpleNamespace(read=lambda _storage_key: b"image")

    feed = get_recently_rented_listings(db_session, "om")
    detail = get_public_listing(db_session, listing.id, "om")

    assert get_public_listings(db_session, "om") == []
    assert [item.id for item in feed] == ([listing.id] if visible else [])
    assert (detail is not None) is visible

    if visible:
        get_listing_photo(db_session, listing.id, photo.id, None, storage)
    else:
        with pytest.raises(ListingPhotoNotFoundError):
            get_listing_photo(db_session, listing.id, photo.id, None, storage)

    # The owner keeps access to their own photo either way.
    get_listing_photo(db_session, listing.id, photo.id, listing.owner_id, storage)


@pytest.mark.parametrize(
    ("hold_offset", "visible"),
    [(timedelta(hours=1), False), (timedelta(seconds=-1), True)],
)
def test_recently_rented_visibility_respects_holds(
    db_session,
    monkeypatch,
    hold_offset,
    visible,
):
    user, property_type, area = create_public_listing_dependencies(db_session)
    now = datetime.now(UTC)
    listing = create_public_listing(
        db_session,
        user,
        property_type,
        area,
        availability_status="rented",
        rented_at=now - timedelta(days=1),
        hold_expires_at=now + hold_offset,
    )

    _assert_rented_listing_visibility(db_session, monkeypatch, listing, visible)


@pytest.mark.parametrize(
    "overrides",
    [
        {"lifecycle_status": status}
        for status in (
            "draft",
            "pending_review",
            "rejected",
            "approved_unpaid",
            "expired",
            "archived",
        )
    ]
    + [{"rented_at": datetime.now(UTC) + timedelta(days=1)}],
)
def test_recently_rented_hidden_listings_have_no_public_access(
    db_session,
    monkeypatch,
    overrides,
):
    user, property_type, area = create_public_listing_dependencies(db_session)
    values = {
        "availability_status": "rented",
        "rented_at": datetime.now(UTC) - timedelta(days=1),
        **overrides,
    }
    listing = create_public_listing(db_session, user, property_type, area, **values)

    _assert_rented_listing_visibility(db_session, monkeypatch, listing, False)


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


def test_create_listing_rejects_inactive_rental_period(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)

    period = db_session.scalar(
        select(PropertyTypeRentalPeriod).where(
            PropertyTypeRentalPeriod.property_type_id == property_type.id,
            PropertyTypeRentalPeriod.period == "monthly",
        )
    )
    period.is_active = False
    db_session.flush()

    with pytest.raises(InvalidRentalPeriodError):
        create_listing(
            db_session,
            owner.id,
            create_listing_data(property_type, area),
        )


def test_update_listing_rejects_inactive_rental_period(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )

    period = db_session.scalar(
        select(PropertyTypeRentalPeriod).where(
            PropertyTypeRentalPeriod.property_type_id == property_type.id,
            PropertyTypeRentalPeriod.period == "weekly",
        )
    )
    period.is_active = False
    db_session.flush()

    with pytest.raises(InvalidRentalPeriodError):
        update_listing(
            db_session,
            listing.id,
            owner.id,
            ListingUpdate(rent_period="weekly"),
        )


def test_unrelated_listing_update_allows_historical_inactive_period(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )

    period = db_session.scalar(
        select(PropertyTypeRentalPeriod).where(
            PropertyTypeRentalPeriod.property_type_id == property_type.id,
            PropertyTypeRentalPeriod.period == "monthly",
        )
    )
    period.is_active = False
    db_session.flush()

    updated = update_listing(
        db_session,
        listing.id,
        owner.id,
        ListingUpdate(title="Updated historical listing"),
    )

    assert updated.title == "Updated historical listing"
    assert updated.rent_period == "monthly"


def test_update_listing_validates_period_when_property_type_changes(db_session):
    owner, property_type, area = create_listing_dependencies(db_session)
    listing = create_listing(
        db_session,
        owner.id,
        create_listing_data(property_type, area),
    )

    new_property_type = PropertyType(
        category_id=property_type.category_id,
        slug="another-property",
        is_active=True,
    )
    db_session.add(new_property_type)
    db_session.flush()

    db_session.add_all(
        [
            PropertyTypeRentalPeriod(
                property_type_id=new_property_type.id,
                period=period,
                display_order=order,
                is_active=period != "monthly",
            )
            for order, period in enumerate(
                ("hourly", "daily", "weekly", "monthly", "yearly")
            )
        ]
    )
    db_session.flush()

    with pytest.raises(InvalidRentalPeriodError):
        update_listing(
            db_session,
            listing.id,
            owner.id,
            ListingUpdate(property_type_id=new_property_type.id),
        )


def test_submit_listing_revision_rejects_newly_inactive_period(db_session):
    owner, property_type, _, listing = create_eligible_listing(db_session)
    revision = create_listing_revision(db_session, listing.id, owner.id)

    update_listing_revision(
        db_session,
        listing.id,
        owner.id,
        revision.id,
        ListingUpdate(title="Proposed title"),
    )

    period = db_session.scalar(
        select(PropertyTypeRentalPeriod).where(
            PropertyTypeRentalPeriod.property_type_id == property_type.id,
            PropertyTypeRentalPeriod.period == "monthly",
        )
    )
    period.is_active = False
    db_session.flush()

    with pytest.raises(InvalidRentalPeriodError):
        submit_listing_revision(
            db_session,
            listing.id,
            owner.id,
            revision.id,
        )


def test_approve_listing_revision_rejects_newly_inactive_period(db_session):
    owner, property_type, _, listing = create_eligible_listing(db_session)
    revision = create_listing_revision(db_session, listing.id, owner.id)

    update_listing_revision(
        db_session,
        listing.id,
        owner.id,
        revision.id,
        ListingUpdate(title="Proposed title"),
    )
    submit_listing_revision(
        db_session,
        listing.id,
        owner.id,
        revision.id,
    )

    period = db_session.scalar(
        select(PropertyTypeRentalPeriod).where(
            PropertyTypeRentalPeriod.property_type_id == property_type.id,
            PropertyTypeRentalPeriod.period == "monthly",
        )
    )
    period.is_active = False
    db_session.flush()

    with pytest.raises(InvalidRentalPeriodError):
        approve_listing_revision(
            db_session,
            listing.id,
            revision.id,
            owner.id,
        )
