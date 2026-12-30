from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import settings
from app.core.database import get_db
from app.core.security import create_access_token
from app.main import app
from app.modules.catalogue.models import (
    CategoryTranslation,
    PropertyCategory,
    PropertyType,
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
from app.modules.listings.service import (
    approve_listing,
    reject_listing,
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
from app.modules.users.models import AuthSession, User
from app.modules.users.phone import normalize_phone_number
from tests.admin_mfa import verify_admin_sessions


@pytest.fixture
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


def register_and_login(client, db_session, phone_number="0912345678"):
    registration = client.post(
        "/auth/register",
        json={
            "full_name": "Listing Owner",
            "phone_number": phone_number,
            "password": "SecurePass123!",
        },
    )
    assert registration.status_code == 201

    login = client.post(
        "/auth/login",
        json={
            "phone_number": phone_number,
            "password": "SecurePass123!",
        },
    )
    assert login.status_code == 200

    normalized_phone_number = normalize_phone_number(phone_number)
    user = db_session.scalar(
        select(User).where(User.phone_number == normalized_phone_number)
    )

    return user, {"Authorization": f"Bearer {login.json()['access_token']}"}


def create_user_headers(db_session, user):
    auth_session = AuthSession(
        user_id=user.id,
        expires_at=datetime.now(UTC)
        + timedelta(days=settings.AUTH_SESSION_EXPIRE_DAYS),
        admin_mfa_verified_at=datetime.now(UTC) if user.is_admin else None,
    )
    db_session.add(auth_session)
    db_session.commit()

    return {
        "Authorization": (
            f"Bearer {create_access_token(str(user.id), str(auth_session.id))}"
        ),
    }


def create_admin_headers(db_session):
    admin = User(
        full_name="Listing Admin",
        phone_number="+251911000099",
        password_hash="test-password-hash",
        is_admin=True,
    )
    db_session.add(admin)
    db_session.commit()
    return admin, create_user_headers(db_session, admin)


def admin_decision_request(
    client,
    listing_id,
    decision,
    headers,
    reason=None,
):
    path = f"/listings/admin/{listing_id}/{decision}"
    if decision == "reject":
        return client.post(path, headers=headers, json={"reason": reason})
    return client.post(path, headers=headers)


def create_listing_dependencies(
    db_session,
    category_slug="residential",
    category_active=True,
    property_type_active=True,
    town_active=True,
    neighborhood_active=True,
    area_active=True,
):
    category = PropertyCategory(
        slug=category_slug,
        is_active=category_active,
    )
    town = Town(
        slug="shashamane",
        is_active=town_active,
    )

    db_session.add_all([category, town])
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

    return property_type, area


def listing_payload(property_type, area, **overrides):
    payload = {
        "property_type_id": str(property_type.id),
        "area_id": str(area.id),
        "title": "Spacious property",
        "description_locale": "en",
        "rent_amount": "15000.00",
        "rent_period": "monthly",
        "description": "Spacious property.",
    }
    payload.update(overrides)
    return payload


def create_listing_for_submission(
    client,
    db_session,
    headers,
    property_type,
    area,
):
    response = client.post(
        "/listings",
        headers=headers,
        json=listing_payload(property_type, area),
    )
    assert response.status_code == 201
    return db_session.get(Listing, UUID(response.json()["id"]))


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


def test_create_listing_successfully(client, db_session):
    user, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)

    response = client.post(
        "/listings",
        headers=headers,
        json=listing_payload(
            property_type,
            area,
            size_sqm="120.50",
            location_detail="Near the main road",
        ),
    )

    assert response.status_code == 201

    data = response.json()

    assert data["property_type_id"] == str(property_type.id)
    assert data["area_id"] == str(area.id)
    assert data["title"] == "Spacious property"
    assert data["description_locale"] == "en"
    assert Decimal(data["rent_amount"]) == Decimal("15000.00")
    assert data["rent_period"] == "monthly"
    assert Decimal(data["size_sqm"]) == Decimal("120.50")
    assert data["location_detail"] == "Near the main road"
    assert data["description"] == "Spacious property."
    assert data["seating_capacity"] is None
    assert data["lifecycle_status"] == "draft"
    assert data["availability_status"] == "available"
    assert "id" in data
    assert "created_at" in data
    assert "updated_at" in data

    # Ownership is internal and must not be exposed in the response.
    assert "owner_id" not in data

    listing = db_session.scalar(select(Listing).where(Listing.id == UUID(data["id"])))
    assert listing is not None
    assert listing.owner_id == user.id
    assert listing.lifecycle_status == "draft"
    assert listing.availability_status == "available"


def test_create_listing_without_optional_fields(client, db_session):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)

    response = client.post(
        "/listings",
        headers=headers,
        json=listing_payload(property_type, area),
    )

    assert response.status_code == 201
    assert response.json()["size_sqm"] is None
    assert response.json()["seating_capacity"] is None
    assert response.json()["location_detail"] is None


def test_unauthenticated_user_cannot_create_listing(client, db_session):
    property_type, area = create_listing_dependencies(db_session)

    response = client.post(
        "/listings",
        json=listing_payload(property_type, area),
    )

    assert response.status_code == 401


def test_owner_can_update_every_supported_listing_field(client, db_session):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(
        db_session,
        category_slug="halls",
    )
    listing = create_listing_for_submission(
        client,
        db_session,
        headers,
        property_type,
        area,
    )
    alternate_property_type = PropertyType(
        category_id=property_type.category_id,
        slug="alternate-hall",
    )
    alternate_area = Area(
        neighborhood_id=area.neighborhood_id,
        slug="area-02",
    )
    db_session.add_all([alternate_property_type, alternate_area])
    db_session.flush()

    db_session.add_all(
        [
            PropertyTypeRentalPeriod(
                property_type_id=alternate_property_type.id,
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

    response = client.patch(
        f"/listings/{listing.id}",
        headers=headers,
        json={
            "property_type_id": str(alternate_property_type.id),
            "area_id": str(alternate_area.id),
            "title": "Updated hall",
            "description_locale": "am",
            "rent_amount": "22500.00",
            "rent_period": "yearly",
            "size_sqm": "145.50",
            "seating_capacity": 180,
            "description": "  Updated hall description.  ",
            "location_detail": "  Near the city center  ",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["property_type_id"] == str(alternate_property_type.id)
    assert data["area_id"] == str(alternate_area.id)
    assert data["title"] == "Updated hall"
    assert data["description_locale"] == "am"
    assert Decimal(data["rent_amount"]) == Decimal("22500.00")
    assert data["rent_period"] == "yearly"
    assert Decimal(data["size_sqm"]) == Decimal("145.50")
    assert data["seating_capacity"] == 180
    assert data["description"] == "Updated hall description."
    assert data["location_detail"] == "Near the city center"
    assert data["lifecycle_status"] == "draft"


@pytest.mark.parametrize(
    "availability_status",
    ["available", "rented", "unavailable"],
)
def test_owner_can_update_published_listing_availability(
    client,
    db_session,
    availability_status,
):
    owner, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client,
        db_session,
        headers,
        property_type,
        area,
    )
    listing.lifecycle_status = "published"
    listing.expires_at = datetime.now(UTC) + timedelta(days=14)
    listing.hold_expires_at = datetime.now(UTC) + timedelta(hours=1)
    db_session.commit()
    original_expiry = listing.expires_at.replace(tzinfo=UTC)
    original_hold = listing.hold_expires_at.replace(tzinfo=UTC)

    response = client.patch(
        f"/listings/{listing.id}/availability",
        headers=headers,
        json={"availability_status": availability_status},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["availability_status"] == availability_status
    assert data["lifecycle_status"] == "published"
    db_session.refresh(listing)
    assert listing.expires_at.replace(tzinfo=UTC) == original_expiry
    assert listing.hold_expires_at.replace(tzinfo=UTC) == original_hold
    if availability_status == "rented":
        assert listing.rented_at is not None
    else:
        assert listing.rented_at is None


@pytest.mark.parametrize("path", [["rented"], ["rented", "unavailable"]])
def test_listing_availability_endpoint_rejects_free_reactivation(
    client,
    db_session,
    path,
):
    owner, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client, db_session, headers, property_type, area
    )
    listing.lifecycle_status = "published"
    db_session.commit()

    def patch(status):
        return client.patch(
            f"/listings/{listing.id}/availability",
            headers=headers,
            json={"availability_status": status},
        )

    for status in path:
        assert patch(status).status_code == 200

    response = patch("available")

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "A rented listing cannot be made available without a new listing payment."
    )
    db_session.refresh(listing)
    assert listing.availability_status == path[-1]
    assert listing.rented_at is not None


def test_listing_availability_endpoint_requires_authentication(client, db_session):
    owner, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client,
        db_session,
        headers,
        property_type,
        area,
    )

    response = client.patch(
        f"/listings/{listing.id}/availability",
        json={"availability_status": "rented"},
    )

    assert response.status_code == 401


def test_listing_availability_endpoint_rejects_non_owner(
    client,
    db_session,
):
    owner, owner_headers = register_and_login(client, db_session)
    other_owner, other_headers = register_and_login(
        client,
        db_session,
        phone_number="0912345679",
    )
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client,
        db_session,
        owner_headers,
        property_type,
        area,
    )
    listing.lifecycle_status = "published"
    db_session.commit()

    response = client.patch(
        f"/listings/{listing.id}/availability",
        headers=other_headers,
        json={"availability_status": "rented"},
    )

    assert other_owner.id != owner.id
    assert response.status_code == 404


def test_listing_availability_endpoint_rejects_non_published_listing(
    client,
    db_session,
):
    owner, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client,
        db_session,
        headers,
        property_type,
        area,
    )

    response = client.patch(
        f"/listings/{listing.id}/availability",
        headers=headers,
        json={"availability_status": "rented"},
    )

    assert response.status_code == 409


def test_owner_can_clear_optional_listing_fields(client, db_session):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(
        db_session,
        category_slug="halls",
    )
    create_response = client.post(
        "/listings",
        headers=headers,
        json=listing_payload(
            property_type,
            area,
            size_sqm="120.00",
            seating_capacity=120,
            location_detail="Original location",
        ),
    )
    assert create_response.status_code == 201
    listing = db_session.get(Listing, UUID(create_response.json()["id"]))
    assert listing is not None
    unchanged_fields = {
        "id": str(listing.id),
        "property_type_id": str(listing.property_type_id),
        "area_id": str(listing.area_id),
        "rent_amount": "15000.00",
        "description": "Spacious property.",
        "lifecycle_status": "draft",
        "availability_status": "available",
    }

    response = client.patch(
        f"/listings/{listing.id}",
        headers=headers,
        json={
            "size_sqm": None,
            "seating_capacity": None,
            "location_detail": None,
        },
    )

    assert response.status_code == 200
    response_data = response.json()
    assert response_data["size_sqm"] is None
    assert response_data["seating_capacity"] is None
    assert response_data["location_detail"] is None
    for field, value in unchanged_fields.items():
        assert response_data[field] == value

    db_session.refresh(listing)
    assert listing.size_sqm is None
    assert listing.seating_capacity is None
    assert listing.location_detail is None
    assert str(listing.id) == unchanged_fields["id"]
    assert str(listing.property_type_id) == unchanged_fields["property_type_id"]
    assert str(listing.area_id) == unchanged_fields["area_id"]
    assert listing.rent_amount == Decimal("15000.00")
    assert listing.description == unchanged_fields["description"]
    assert listing.lifecycle_status == unchanged_fields["lifecycle_status"]
    assert listing.availability_status == unchanged_fields["availability_status"]


@pytest.mark.parametrize("lifecycle_status", ["draft", "rejected"])
def test_owner_can_update_draft_and_rejected_listings(
    client,
    db_session,
    lifecycle_status,
):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client,
        db_session,
        headers,
        property_type,
        area,
    )
    listing.lifecycle_status = lifecycle_status
    db_session.commit()

    response = client.patch(
        f"/listings/{listing.id}",
        headers=headers,
        json={"rent_amount": "17500.00"},
    )

    assert response.status_code == 200
    assert Decimal(response.json()["rent_amount"]) == Decimal("17500.00")


def test_editing_rejected_listing_returns_latest_rejection_reason(
    client,
    db_session,
):
    owner, owner_headers = register_and_login(client, db_session)
    admin, _ = create_admin_headers(db_session)
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client,
        db_session,
        owner_headers,
        property_type,
        area,
    )
    listing.lifecycle_status = "pending_review"
    db_session.commit()
    reject_listing(db_session, listing.id, admin.id, "  Update the photos.  ")
    review = db_session.scalar(
        select(ListingReview).where(ListingReview.listing_id == listing.id)
    )
    assert review is not None

    response = client.patch(
        f"/listings/{listing.id}",
        headers=owner_headers,
        json={"description": "Revised listing description."},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["description"] == "Revised listing description."
    assert data["lifecycle_status"] == "rejected"
    assert data["latest_review_decision"] == "rejected"
    assert data["rejection_reason"] == "Update the photos."
    db_session.refresh(review)
    assert review.reason == "Update the photos."

    mine_response = client.get("/listings/mine", headers=owner_headers)
    assert mine_response.status_code == 200
    mine_data = mine_response.json()[0]
    assert mine_data["latest_review_decision"] == data["latest_review_decision"]
    assert mine_data["rejection_reason"] == data["rejection_reason"]


@pytest.mark.parametrize(
    "lifecycle_status",
    ["pending_review", "approved_unpaid", "published", "expired", "archived"],
)
def test_owner_cannot_update_listing_outside_editable_states(
    client,
    db_session,
    lifecycle_status,
):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client,
        db_session,
        headers,
        property_type,
        area,
    )
    listing.lifecycle_status = lifecycle_status
    db_session.commit()

    response = client.patch(
        f"/listings/{listing.id}",
        headers=headers,
        json={"description": "New description."},
    )

    assert response.status_code == 409
    db_session.refresh(listing)
    assert listing.description == "Spacious property."


def test_owner_cannot_update_another_owners_listing(client, db_session):
    owner, owner_headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client,
        db_session,
        owner_headers,
        property_type,
        area,
    )
    other_owner = User(
        full_name="Another Listing Owner",
        phone_number="+251911000098",
        password_hash="test-password-hash",
    )
    db_session.add(other_owner)
    db_session.commit()
    other_headers = create_user_headers(db_session, other_owner)

    response = client.patch(
        f"/listings/{listing.id}",
        headers=other_headers,
        json={"description": "Unauthorized update."},
    )

    assert response.status_code == 404
    db_session.refresh(listing)
    assert listing.owner_id == owner.id
    assert listing.description == "Spacious property."


def test_update_listing_returns_404_for_unknown_listing(client, db_session):
    _, headers = register_and_login(client, db_session)

    response = client.patch(
        f"/listings/{uuid4()}",
        headers=headers,
        json={"description": "Updated description."},
    )

    assert response.status_code == 404


def test_unauthenticated_user_cannot_update_listing(client):
    response = client.patch(
        f"/listings/{uuid4()}",
        json={"description": "Updated description."},
    )

    assert response.status_code == 401


@pytest.mark.parametrize("invalid_reference", ["property_type", "area"])
def test_update_listing_rejects_unknown_references(
    client,
    db_session,
    invalid_reference,
):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client,
        db_session,
        headers,
        property_type,
        area,
    )
    field = f"{invalid_reference}_id"
    response = client.patch(
        f"/listings/{listing.id}",
        headers=headers,
        json={field: str(uuid4())},
    )

    assert response.status_code == 404


@pytest.mark.parametrize("invalid_target", ["property_type", "area"])
def test_update_listing_rejects_inactive_references(
    client,
    db_session,
    invalid_target,
):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client,
        db_session,
        headers,
        property_type,
        area,
    )
    if invalid_target == "property_type":
        property_type.is_active = False
        payload = {"property_type_id": str(property_type.id)}
    else:
        area.neighborhood.town.is_active = False
        payload = {"area_id": str(area.id)}
    db_session.commit()

    response = client.patch(
        f"/listings/{listing.id}",
        headers=headers,
        json=payload,
    )

    assert response.status_code == 404


def test_update_listing_rejects_seating_capacity_for_non_halls(
    client,
    db_session,
):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client,
        db_session,
        headers,
        property_type,
        area,
    )

    response = client.patch(
        f"/listings/{listing.id}",
        headers=headers,
        json={"seating_capacity": 80},
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"description": "  "},
        {"description": None},
        {"rent_amount": None},
        {"rent_amount": "0"},
        {"size_sqm": "0"},
    ],
)
def test_update_listing_rejects_invalid_payloads(client, db_session, payload):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client,
        db_session,
        headers,
        property_type,
        area,
    )

    response = client.patch(
        f"/listings/{listing.id}",
        headers=headers,
        json=payload,
    )

    assert response.status_code == 422


def test_owner_can_submit_listing_with_minimum_photos(client, db_session):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client,
        db_session,
        headers,
        property_type,
        area,
    )
    add_listing_photos(
        db_session,
        listing,
        settings.MIN_PHOTOS_PER_LISTING,
    )

    response = client.post(f"/listings/{listing.id}/submit", headers=headers)

    assert response.status_code == 200
    assert response.json()["id"] == str(listing.id)
    assert response.json()["lifecycle_status"] == "pending_review"
    db_session.refresh(listing)
    assert listing.lifecycle_status == "pending_review"


@pytest.mark.parametrize(
    ("inactive_target", "expected_status"),
    [
        ("property_type", 404),
        ("category", 404),
        ("area", 404),
        ("neighborhood", 404),
        ("town", 404),
        ("rental_period", 422),
    ],
)
def test_submission_rejects_inactive_saved_dependencies(
    client,
    db_session,
    inactive_target,
    expected_status,
):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client,
        db_session,
        headers,
        property_type,
        area,
    )
    add_listing_photos(db_session, listing, settings.MIN_PHOTOS_PER_LISTING)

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

    db_session.commit()

    response = client.post(
        f"/listings/{listing.id}/submit",
        headers=headers,
    )

    assert response.status_code == expected_status
    db_session.refresh(listing)
    assert listing.lifecycle_status == "draft"


def test_submission_rejects_seating_capacity_for_non_halls_category(
    client,
    db_session,
):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(
        db_session,
        category_slug="halls",
    )
    response = client.post(
        "/listings",
        headers=headers,
        json=listing_payload(
            property_type,
            area,
            seating_capacity=100,
        ),
    )
    assert response.status_code == 201
    listing = db_session.get(Listing, UUID(response.json()["id"]))
    add_listing_photos(db_session, listing, settings.MIN_PHOTOS_PER_LISTING)

    property_type.category.slug = "residential"
    db_session.commit()

    response = client.post(
        f"/listings/{listing.id}/submit",
        headers=headers,
    )

    assert response.status_code == 422
    assert "Seating capacity is only allowed for halls" in response.json()["detail"]
    db_session.refresh(listing)
    assert listing.lifecycle_status == "draft"


def test_submission_requires_minimum_photos_without_changing_status(
    client,
    db_session,
):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client,
        db_session,
        headers,
        property_type,
        area,
    )

    response = client.post(f"/listings/{listing.id}/submit", headers=headers)

    assert response.status_code == 422
    assert str(settings.MIN_PHOTOS_PER_LISTING) in response.json()["detail"]
    db_session.refresh(listing)
    assert listing.lifecycle_status == "draft"


def test_rejected_listing_can_be_resubmitted_after_correction(client, db_session):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client,
        db_session,
        headers,
        property_type,
        area,
    )
    listing.lifecycle_status = "rejected"
    db_session.commit()

    insufficient_response = client.post(
        f"/listings/{listing.id}/submit",
        headers=headers,
    )
    assert insufficient_response.status_code == 422
    assert listing.lifecycle_status == "rejected"

    add_listing_photos(db_session, listing, settings.MIN_PHOTOS_PER_LISTING)
    response = client.post(f"/listings/{listing.id}/submit", headers=headers)

    assert response.status_code == 200
    assert response.json()["lifecycle_status"] == "pending_review"


@pytest.mark.parametrize("lifecycle_status", ["pending_review", "published"])
def test_submission_rejects_invalid_lifecycle_state(
    client,
    db_session,
    lifecycle_status,
):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client,
        db_session,
        headers,
        property_type,
        area,
    )
    listing.lifecycle_status = lifecycle_status
    db_session.commit()

    response = client.post(f"/listings/{listing.id}/submit", headers=headers)

    assert response.status_code == 409
    db_session.refresh(listing)
    assert listing.lifecycle_status == lifecycle_status


def test_submission_requires_authentication(client, db_session):
    response = client.post(f"/listings/{uuid4()}/submit")

    assert response.status_code == 401


def test_submission_hides_unknown_and_other_owner_listings(client, db_session):
    owner, owner_headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client,
        db_session,
        owner_headers,
        property_type,
        area,
    )

    other_user = User(
        full_name="Other User",
        phone_number="+251911000099",
        password_hash="test-password-hash",
    )
    db_session.add(other_user)
    db_session.commit()
    other_headers = create_user_headers(db_session, other_user)

    unknown_response = client.post(
        f"/listings/{uuid4()}/submit",
        headers=other_headers,
    )
    other_owner_response = client.post(
        f"/listings/{listing.id}/submit",
        headers=other_headers,
    )

    assert unknown_response.status_code == 404
    assert other_owner_response.status_code == 404


def test_create_listing_with_unknown_property_type_returns_404(
    client,
    db_session,
):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)

    response = client.post(
        "/listings",
        headers=headers,
        json=listing_payload(property_type, area, property_type_id=str(uuid4())),
    )

    assert response.status_code == 404


@pytest.mark.parametrize("inactive_target", ["category", "property_type"])
def test_create_listing_with_inactive_property_type_returns_404(
    client,
    db_session,
    inactive_target,
):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)

    if inactive_target == "category":
        property_type.category.is_active = False
    else:
        property_type.is_active = False

    db_session.commit()

    response = client.post(
        "/listings",
        headers=headers,
        json=listing_payload(property_type, area),
    )

    assert response.status_code == 404


def test_create_listing_with_unknown_area_returns_404(client, db_session):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)

    response = client.post(
        "/listings",
        headers=headers,
        json=listing_payload(property_type, area, area_id=str(uuid4())),
    )

    assert response.status_code == 404


@pytest.mark.parametrize(
    "inactive_target",
    ["town", "neighborhood", "area"],
)
def test_create_listing_with_inactive_location_returns_404(
    client,
    db_session,
    inactive_target,
):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)

    if inactive_target == "area":
        area.is_active = False
    elif inactive_target == "neighborhood":
        area.neighborhood.is_active = False
    else:
        area.neighborhood.town.is_active = False

    db_session.commit()

    response = client.post(
        "/listings",
        headers=headers,
        json=listing_payload(property_type, area),
    )

    assert response.status_code == 404


def test_non_halls_listing_rejects_seating_capacity(client, db_session):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(
        db_session,
        category_slug="residential",
    )

    response = client.post(
        "/listings",
        headers=headers,
        json=listing_payload(
            property_type,
            area,
            seating_capacity=200,
        ),
    )

    assert response.status_code == 422
    assert response.json()["detail"] == ("Seating capacity is only allowed for halls.")


@pytest.mark.parametrize(
    "protected_field,protected_value",
    [
        ("owner_id", str(uuid4())),
        ("lifecycle_status", "published"),
        ("availability_status", "rented"),
    ],
)
def test_create_listing_rejects_protected_fields(
    client,
    db_session,
    protected_field,
    protected_value,
):
    _, headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)

    response = client.post(
        "/listings",
        headers=headers,
        json=listing_payload(
            property_type,
            area,
            **{protected_field: protected_value},
        ),
    )

    assert response.status_code == 422


def create_public_listing_dependencies(db_session):
    property_type, area = create_listing_dependencies(db_session)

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
            CategoryTranslation(
                category_id=category.id,
                locale="en",
                label="Residential",
            ),
            PropertyTypeTranslation(
                property_type_id=property_type.id,
                locale="om",
                label="Mana",
            ),
            PropertyTypeTranslation(
                property_type_id=property_type.id,
                locale="en",
                label="House",
            ),
            TownTranslation(
                town_id=town.id,
                locale="om",
                label="Shashamane",
            ),
            TownTranslation(
                town_id=town.id,
                locale="en",
                label="Shashamane",
            ),
            NeighborhoodTranslation(
                neighborhood_id=neighborhood.id,
                locale="om",
                label="Abosto",
            ),
            NeighborhoodTranslation(
                neighborhood_id=neighborhood.id,
                locale="en",
                label="Abosto",
            ),
            AreaTranslation(
                area_id=area.id,
                locale="om",
                label="Naannoo 01",
            ),
            AreaTranslation(
                area_id=area.id,
                locale="en",
                label="Area 01",
            ),
        ]
    )

    db_session.flush()

    return property_type, area


def create_public_listing(
    db_session,
    owner,
    property_type,
    area,
    **overrides,
):
    listing_data = {
        "owner_id": owner.id,
        "property_type_id": property_type.id,
        "area_id": area.id,
        "title": "Spacious property",
        "description_locale": "en",
        "rent_amount": Decimal("15000.00"),
        "rent_period": "monthly",
        "size_sqm": Decimal("120.50"),
        "description": "Spacious property.",
        "location_detail": "Near the main road",
        "lifecycle_status": "published",
        "availability_status": "available",
    }
    listing_data.update(overrides)

    listing = Listing(**listing_data)
    db_session.add(listing)
    db_session.flush()

    return listing


def test_anonymous_user_can_browse_public_listings(client, db_session):
    owner, _ = register_and_login(client, db_session)
    property_type, area = create_public_listing_dependencies(db_session)

    listing = create_public_listing(
        db_session,
        owner,
        property_type,
        area,
    )
    photos = add_listing_photos(
        db_session,
        listing,
        2,
        insertion_order=[1, 0],
    )

    response = client.get("/listings")

    assert response.status_code == 200

    data = response.json()

    assert len(data) == 1
    assert data[0]["id"] == str(listing.id)
    assert data[0]["category"]["label"] == "Mana jireenyaa"
    assert data[0]["property_type"]["label"] == "Mana"
    assert data[0]["location"]["town"]["label"] == "Shashamane"
    assert "owner" not in data[0]
    assert "phone_number" not in data[0]
    assert "email" not in data[0]
    assert owner.phone_number not in response.text
    assert data[0]["photos"] == [
        {
            "id": str(photo.id),
            "position": photo.position,
            "url": f"/listings/{listing.id}/photos/{photo.id}/file",
        }
        for photo in sorted(photos, key=lambda photo: photo.position)
    ]
    assert "storage_key" not in response.text


def test_public_listings_support_english_locale(client, db_session):
    owner, _ = register_and_login(client, db_session)
    property_type, area = create_public_listing_dependencies(db_session)

    create_public_listing(
        db_session,
        owner,
        property_type,
        area,
    )

    response = client.get("/listings?locale=en")

    assert response.status_code == 200

    data = response.json()

    assert data[0]["category"]["label"] == "Residential"
    assert data[0]["property_type"]["label"] == "House"


def test_public_listing_endpoints_use_town_primary_language_when_locale_omitted(
    client,
    db_session,
):
    owner, _ = register_and_login(client, db_session)
    property_type, area = create_public_listing_dependencies(db_session)
    area.neighborhood.town.primary_language = "en"
    listing = create_public_listing(db_session, owner, property_type, area)
    rented_listing = create_public_listing(
        db_session,
        owner,
        property_type,
        area,
        availability_status="rented",
        rented_at=datetime.now(UTC),
    )
    db_session.commit()

    responses = [
        client.get("/listings"),
        client.get(f"/listings/{listing.id}"),
        client.get("/listings/recently-rented"),
    ]

    for response in responses:
        assert response.status_code == 200
        response_data = response.json()
        item = response_data[0] if isinstance(response_data, list) else response_data
        assert item["category"]["label"] == "Residential"
        assert item["property_type"]["label"] == "House"

    assert responses[2].json()[0]["id"] == str(rented_listing.id)


def test_public_listing_collections_resolve_default_language_per_town(
    client,
    db_session,
):
    owner, _ = register_and_login(client, db_session)
    property_type, area = create_public_listing_dependencies(db_session)
    first_listing = create_public_listing(db_session, owner, property_type, area)
    second_town = Town(
        slug="adama",
        primary_language="en",
        translations=[
            TownTranslation(locale="om", label="Adaamaa"),
            TownTranslation(locale="en", label="Adama"),
        ],
        neighborhoods=[
            Neighborhood(
                slug="basha",
                translations=[
                    NeighborhoodTranslation(locale="om", label="Baashaa"),
                    NeighborhoodTranslation(locale="en", label="Basha"),
                ],
                areas=[
                    Area(
                        slug="area-02",
                        translations=[
                            AreaTranslation(locale="om", label="Naannoo 02"),
                            AreaTranslation(locale="en", label="Area 02"),
                        ],
                    )
                ],
            )
        ],
    )
    db_session.add(second_town)
    db_session.flush()
    second_area = second_town.neighborhoods[0].areas[0]
    second_listing = create_public_listing(
        db_session,
        owner,
        property_type,
        second_area,
    )
    db_session.commit()

    response = client.get("/listings")

    assert response.status_code == 200
    listings_by_id = {item["id"]: item for item in response.json()}
    assert listings_by_id[str(first_listing.id)]["category"]["label"] == (
        "Mana jireenyaa"
    )
    assert listings_by_id[str(second_listing.id)]["category"]["label"] == (
        "Residential"
    )
    assert listings_by_id[str(first_listing.id)]["location"]["town"]["label"] == (
        "Shashamane"
    )
    assert listings_by_id[str(second_listing.id)]["location"]["town"]["label"] == (
        "Adama"
    )


def test_public_listing_details_are_available_anonymously(
    client,
    db_session,
):
    owner, _ = register_and_login(client, db_session)
    property_type, area = create_public_listing_dependencies(db_session)

    listing = create_public_listing(
        db_session,
        owner,
        property_type,
        area,
    )
    photos = add_listing_photos(db_session, listing, 2)

    response = client.get(f"/listings/{listing.id}")

    assert response.status_code == 200

    data = response.json()

    assert data["id"] == str(listing.id)
    assert data["availability_status"] == "available"
    assert data["title"] == listing.title
    assert data["description_locale"] == listing.description_locale
    assert Decimal(data["rent_amount"]) == Decimal("15000.00")
    assert data["rent_period"] == listing.rent_period
    assert data["location_detail"] == "Near the main road"
    assert data["photos"] == [
        {
            "id": str(photo.id),
            "position": photo.position,
            "url": f"/listings/{listing.id}/photos/{photo.id}/file",
        }
        for photo in photos
    ]

    assert "owner_id" not in data
    assert "phone_number" not in data
    assert "password_hash" not in data
    assert "storage_key" not in data
    assert "latest_review_decision" not in data
    assert "rejection_reason" not in data


def test_public_listing_without_photos_returns_empty_list(client, db_session):
    owner, _ = register_and_login(client, db_session)
    property_type, area = create_public_listing_dependencies(db_session)
    listing = create_public_listing(
        db_session,
        owner,
        property_type,
        area,
    )

    response = client.get(f"/listings/{listing.id}")

    assert response.status_code == 200
    assert response.json()["photos"] == []


def test_admin_can_retrieve_pending_review_listings(client, db_session):
    admin, headers = register_and_login(client, db_session)
    admin.is_admin = True
    db_session.commit()
    verify_admin_sessions(db_session, admin)
    property_type, area = create_public_listing_dependencies(db_session)
    listing = create_public_listing(
        db_session,
        admin,
        property_type,
        area,
        lifecycle_status="pending_review",
    )
    photos = add_listing_photos(
        db_session,
        listing,
        2,
        insertion_order=[1, 0],
    )

    response = client.get(
        "/listings/admin/pending-review",
        headers=headers,
    )

    assert response.status_code == 200
    assert len(response.json()) == 1
    data = response.json()[0]
    assert data["id"] == str(listing.id)
    assert data["lifecycle_status"] == "pending_review"
    assert data["owner"] == {
        "id": str(admin.id),
        "full_name": admin.full_name,
        "phone_number": admin.phone_number,
        "email": admin.email,
    }
    assert data["category"]["label"] == "Mana jireenyaa"
    assert data["property_type"]["label"] == "Mana"
    assert data["location"]["town"]["label"] == "Shashamane"
    assert data["photos"] == [
        {
            "id": str(photo.id),
            "position": photo.position,
            "url": f"/listings/{listing.id}/photos/{photo.id}/file",
        }
        for photo in sorted(photos, key=lambda photo: photo.position)
    ]
    assert "storage_key" not in response.text


def test_non_admin_cannot_retrieve_pending_review_listings(client, db_session):
    _, headers = register_and_login(client, db_session)

    response = client.get(
        "/listings/admin/pending-review",
        headers=headers,
    )

    assert response.status_code == 403


def test_pending_review_queue_requires_authentication(client):
    response = client.get("/listings/admin/pending-review")

    assert response.status_code == 401


def test_pending_review_queue_excludes_other_lifecycle_states(client, db_session):
    admin, headers = register_and_login(client, db_session)
    admin.is_admin = True
    db_session.commit()
    verify_admin_sessions(db_session, admin)
    property_type, area = create_public_listing_dependencies(db_session)

    for lifecycle_status in [
        "draft",
        "rejected",
        "published",
        "approved_unpaid",
        "expired",
        "archived",
    ]:
        create_public_listing(
            db_session,
            admin,
            property_type,
            area,
            lifecycle_status=lifecycle_status,
        )

    pending_listing = create_public_listing(
        db_session,
        admin,
        property_type,
        area,
        lifecycle_status="pending_review",
    )

    response = client.get(
        "/listings/admin/pending-review",
        headers=headers,
    )

    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [str(pending_listing.id)]


def test_pending_review_queue_returns_empty_list(client, db_session):
    admin, headers = register_and_login(client, db_session)
    admin.is_admin = True
    db_session.commit()
    verify_admin_sessions(db_session, admin)

    response = client.get(
        "/listings/admin/pending-review",
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json() == []


def test_admin_can_approve_and_reject_pending_listings(client, db_session):
    owner, _ = register_and_login(client, db_session)
    admin, headers = create_admin_headers(db_session)
    property_type, area = create_public_listing_dependencies(db_session)
    approval_listing = create_public_listing(
        db_session,
        owner,
        property_type,
        area,
        lifecycle_status="pending_review",
    )
    rejection_listing = create_public_listing(
        db_session,
        owner,
        property_type,
        area,
        lifecycle_status="pending_review",
    )

    approval_response = admin_decision_request(
        client,
        approval_listing.id,
        "approve",
        headers,
    )
    rejection_response = admin_decision_request(
        client,
        rejection_listing.id,
        "reject",
        headers,
        reason="  Add clearer photos.  ",
    )

    assert approval_response.status_code == 200
    assert approval_response.json()["lifecycle_status"] == "approved_unpaid"
    assert approval_response.json()["latest_review_decision"] == "approved"
    assert approval_response.json()["rejection_reason"] is None
    db_session.refresh(approval_listing)
    assert approval_listing.expires_at is None

    assert rejection_response.status_code == 200
    assert rejection_response.json()["lifecycle_status"] == "rejected"
    assert rejection_response.json()["latest_review_decision"] == "rejected"
    assert rejection_response.json()["rejection_reason"] == "Add clearer photos."

    approval_review = db_session.scalar(
        select(ListingReview).where(ListingReview.listing_id == approval_listing.id)
    )
    rejection_review = db_session.scalar(
        select(ListingReview).where(ListingReview.listing_id == rejection_listing.id)
    )
    assert approval_review is not None
    assert approval_review.admin_id == admin.id
    assert approval_review.decision == "approved"
    assert approval_review.reason is None
    assert rejection_review is not None
    assert rejection_review.admin_id == admin.id
    assert rejection_review.decision == "rejected"
    assert rejection_review.reason == "Add clearer photos."


@pytest.mark.parametrize(
    ("decision", "reason"),
    [("approve", None), ("reject", "Please correct the listing.")],
)
def test_listing_review_endpoints_require_authentication(
    client,
    decision,
    reason,
):
    response = admin_decision_request(
        client,
        uuid4(),
        decision,
        headers=None,
        reason=reason,
    )

    assert response.status_code == 401


@pytest.mark.parametrize(
    ("decision", "reason"),
    [("approve", None), ("reject", "Please correct the listing.")],
)
def test_non_admin_cannot_review_listings(
    client,
    db_session,
    decision,
    reason,
):
    _, headers = register_and_login(client, db_session)

    response = admin_decision_request(
        client,
        uuid4(),
        decision,
        headers,
        reason=reason,
    )

    assert response.status_code == 403


@pytest.mark.parametrize(
    ("decision", "reason"),
    [("approve", None), ("reject", "Please correct the listing.")],
)
def test_review_endpoints_return_404_for_missing_listing(
    client,
    db_session,
    decision,
    reason,
):
    _, headers = create_admin_headers(db_session)

    response = admin_decision_request(
        client,
        uuid4(),
        decision,
        headers,
        reason=reason,
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Listing not found."


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_review_endpoints_reject_non_pending_listing(
    client,
    db_session,
    decision,
):
    owner, _ = register_and_login(client, db_session)
    _, headers = create_admin_headers(db_session)
    property_type, area = create_public_listing_dependencies(db_session)
    listing = create_public_listing(
        db_session,
        owner,
        property_type,
        area,
        lifecycle_status="draft",
    )
    db_session.commit()

    response = admin_decision_request(
        client,
        listing.id,
        decision,
        headers,
        reason="Please correct the listing.",
    )

    assert response.status_code == 409
    db_session.refresh(listing)
    assert listing.lifecycle_status == "draft"


def test_rejection_endpoint_rejects_whitespace_reason(client, db_session):
    owner, _ = register_and_login(client, db_session)
    _, headers = create_admin_headers(db_session)
    property_type, area = create_public_listing_dependencies(db_session)
    listing = create_public_listing(
        db_session,
        owner,
        property_type,
        area,
        lifecycle_status="pending_review",
    )

    response = admin_decision_request(
        client,
        listing.id,
        "reject",
        headers,
        reason="  \t ",
    )

    assert response.status_code == 422
    db_session.refresh(listing)
    assert listing.lifecycle_status == "pending_review"
    assert db_session.scalars(select(ListingReview)).all() == []


def test_owner_can_list_all_own_lifecycle_states_only(client, db_session):
    owner, headers = register_and_login(client, db_session)
    property_type, area = create_public_listing_dependencies(db_session)
    lifecycle_statuses = [
        "draft",
        "pending_review",
        "rejected",
        "approved_unpaid",
        "published",
        "expired",
        "archived",
    ]
    owner_listings = [
        create_public_listing(
            db_session,
            owner,
            property_type,
            area,
            lifecycle_status=lifecycle_status,
        )
        for lifecycle_status in lifecycle_statuses
    ]
    other_owner = User(
        full_name="Another Owner",
        phone_number="+251911000098",
        password_hash="test-password-hash",
    )
    db_session.add(other_owner)
    db_session.flush()
    other_listing = create_public_listing(
        db_session,
        other_owner,
        property_type,
        area,
        lifecycle_status="draft",
    )
    db_session.commit()

    response = client.get("/listings/mine", headers=headers)

    assert response.status_code == 200
    results = response.json()
    assert {item["id"] for item in results} == {
        str(listing.id) for listing in owner_listings
    }
    assert other_listing.id not in {UUID(item["id"]) for item in results}
    assert {item["lifecycle_status"] for item in results} == set(lifecycle_statuses)
    assert all(item["latest_review_decision"] is None for item in results)
    assert all(item["rejection_reason"] is None for item in results)


def test_owner_listings_show_latest_rejection_then_later_approval(
    client,
    db_session,
):
    owner, owner_headers = register_and_login(client, db_session)
    admin, _ = create_admin_headers(db_session)
    property_type, area = create_public_listing_dependencies(db_session)
    listing = create_public_listing(
        db_session,
        owner,
        property_type,
        area,
        lifecycle_status="pending_review",
    )
    add_listing_photos(
        db_session,
        listing,
        settings.MIN_PHOTOS_PER_LISTING,
    )
    db_session.commit()

    reject_listing(db_session, listing.id, admin.id, "  Update the photos.  ")
    rejection = db_session.scalar(
        select(ListingReview).where(
            ListingReview.listing_id == listing.id,
            ListingReview.decision == "rejected",
        )
    )
    assert rejection is not None
    rejection.created_at = datetime(2025, 1, 1, tzinfo=UTC)
    db_session.commit()

    rejected_response = client.get("/listings/mine", headers=owner_headers)
    assert rejected_response.status_code == 200
    rejected_listing = rejected_response.json()[0]
    assert rejected_listing["latest_review_decision"] == "rejected"
    assert rejected_listing["rejection_reason"] == "Update the photos."

    submit_listing_for_review(db_session, listing.id, owner.id)
    approve_listing(db_session, listing.id, admin.id)

    approved_response = client.get("/listings/mine", headers=owner_headers)
    assert approved_response.status_code == 200
    approved_listing = approved_response.json()[0]
    assert approved_listing["lifecycle_status"] == "approved_unpaid"
    assert approved_listing["latest_review_decision"] == "approved"
    assert approved_listing["rejection_reason"] is None


def test_owner_with_no_listings_receives_empty_list(client, db_session):
    _, headers = register_and_login(client, db_session)

    response = client.get("/listings/mine", headers=headers)

    assert response.status_code == 200
    assert response.json() == []


def test_owner_listings_endpoint_requires_authentication(client):
    response = client.get("/listings/mine")

    assert response.status_code == 401


def test_public_listing_details_return_404_for_non_public_listing(
    client,
    db_session,
):
    owner, _ = register_and_login(client, db_session)
    property_type, area = create_public_listing_dependencies(db_session)

    listing = create_public_listing(
        db_session,
        owner,
        property_type,
        area,
        lifecycle_status="pending_review",
    )

    response = client.get(f"/listings/{listing.id}")

    assert response.status_code == 404


def test_public_listing_details_return_404_for_unknown_id(client):
    response = client.get(f"/listings/{uuid4()}")

    assert response.status_code == 404


def test_recently_rented_endpoint_returns_recent_listings(
    client,
    db_session,
):
    owner, _ = register_and_login(client, db_session)
    property_type, area = create_public_listing_dependencies(db_session)

    listing = create_public_listing(
        db_session,
        owner,
        property_type,
        area,
        availability_status="rented",
        rented_at=datetime.now(UTC),
    )
    photos = add_listing_photos(db_session, listing, 2)

    response = client.get("/listings/recently-rented")

    assert response.status_code == 200

    data = response.json()

    assert len(data) == 1
    assert data[0]["id"] == str(listing.id)
    assert data[0]["availability_status"] == "rented"
    assert data[0]["photos"] == [
        {
            "id": str(photo.id),
            "position": photo.position,
            "url": f"/listings/{listing.id}/photos/{photo.id}/file",
        }
        for photo in photos
    ]
    assert "storage_key" not in response.text

    detail_response = client.get(f"/listings/{listing.id}")
    assert detail_response.status_code == 200
    assert detail_response.json()["availability_status"] == "rented"


def test_held_rented_listing_is_hidden_from_public_endpoints(client, db_session):
    owner, _ = register_and_login(client, db_session)
    property_type, area = create_public_listing_dependencies(db_session)
    listing = create_public_listing(
        db_session,
        owner,
        property_type,
        area,
        availability_status="rented",
        rented_at=datetime.now(UTC) - timedelta(days=1),
        hold_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    photo = add_listing_photos(db_session, listing, 1)[0]
    db_session.commit()

    feed = client.get("/listings/recently-rented")

    assert feed.status_code == 200
    assert feed.json() == []
    assert client.get(f"/listings/{listing.id}").status_code == 404
    photo_url = f"/listings/{listing.id}/photos/{photo.id}/file"
    assert client.get(photo_url).status_code == 404


def test_public_listing_rejects_unsupported_locale(client):
    response = client.get("/listings?locale=fr")

    assert response.status_code == 422


def test_recently_rented_endpoint_is_not_treated_as_listing_id(client):
    response = client.get("/listings/recently-rented")

    assert response.status_code == 200


def test_owner_can_create_listing_revision(client, db_session):
    owner, owner_headers = register_and_login(client, db_session)
    admin, admin_headers = create_admin_headers(db_session)
    property_type, area = create_listing_dependencies(db_session)

    listing = create_listing_for_submission(
        client,
        db_session,
        owner_headers,
        property_type,
        area,
    )

    # Approve the original listing.
    listing.lifecycle_status = "pending_review"
    db_session.commit()

    approval_response = client.post(
        f"/listings/admin/{listing.id}/approve",
        headers=admin_headers,
    )
    assert approval_response.status_code == 200
    assert approval_response.json()["lifecycle_status"] == "approved_unpaid"

    # Create a revision.
    response = client.post(
        f"/listings/{listing.id}/revisions",
        headers=owner_headers,
    )

    assert response.status_code == 201
    data = response.json()

    assert data["listing_id"] == str(listing.id)
    assert data["revision_number"] == 1
    assert data["status"] == "draft"
    assert data["base_listing_version"] == listing.content_version
    assert data["base_snapshot"] == data["proposed_snapshot"]
    assert data["supersedes_revision_id"] is None

    revision = db_session.get(ListingRevision, UUID(data["id"]))
    assert revision is not None
    assert revision.created_by_id == owner.id


def test_non_owner_cannot_create_listing_revision(client, db_session):
    owner, owner_headers = register_and_login(client, db_session)
    other_user, other_headers = register_and_login(
        client, db_session, phone_number="0912345679"
    )
    admin, admin_headers = create_admin_headers(db_session)
    property_type, area = create_listing_dependencies(db_session)

    listing = create_listing_for_submission(
        client, db_session, owner_headers, property_type, area
    )

    listing.lifecycle_status = "pending_review"
    db_session.commit()

    approval_response = client.post(
        f"/listings/admin/{listing.id}/approve",
        headers=admin_headers,
    )
    assert approval_response.status_code == 200

    response = client.post(
        f"/listings/{listing.id}/revisions",
        headers=other_headers,
    )

    assert response.status_code == 404


def test_owner_cannot_create_revision_for_draft_listing(client, db_session):
    owner, owner_headers = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)

    listing = create_listing_for_submission(
        client, db_session, owner_headers, property_type, area
    )

    response = client.post(
        f"/listings/{listing.id}/revisions",
        headers=owner_headers,
    )

    assert response.status_code == 409


def test_owner_cannot_create_second_active_revision(client, db_session):
    owner, owner_headers = register_and_login(client, db_session)
    admin, admin_headers = create_admin_headers(db_session)
    property_type, area = create_listing_dependencies(db_session)

    listing = create_listing_for_submission(
        client, db_session, owner_headers, property_type, area
    )

    listing.lifecycle_status = "pending_review"
    db_session.commit()

    approval_response = client.post(
        f"/listings/admin/{listing.id}/approve",
        headers=admin_headers,
    )
    assert approval_response.status_code == 200

    first_response = client.post(
        f"/listings/{listing.id}/revisions",
        headers=owner_headers,
    )
    assert first_response.status_code == 201

    second_response = client.post(
        f"/listings/{listing.id}/revisions",
        headers=owner_headers,
    )

    assert second_response.status_code == 409


def test_owner_can_update_draft_listing_revision(client, db_session):
    owner, owner_headers = register_and_login(client, db_session)
    admin, admin_headers = create_admin_headers(db_session)
    property_type, area = create_listing_dependencies(db_session)

    listing = create_listing_for_submission(
        client, db_session, owner_headers, property_type, area
    )

    listing.lifecycle_status = "pending_review"
    db_session.commit()

    approval_response = client.post(
        f"/listings/admin/{listing.id}/approve",
        headers=admin_headers,
    )
    assert approval_response.status_code == 200

    create_response = client.post(
        f"/listings/{listing.id}/revisions",
        headers=owner_headers,
    )
    assert create_response.status_code == 201

    revision_id = create_response.json()["id"]

    update_response = client.patch(
        f"/listings/{listing.id}/revisions/{revision_id}",
        headers=owner_headers,
        json={"rent_amount": "18000.00"},
    )

    assert update_response.status_code == 200
    data = update_response.json()

    assert data["status"] == "draft"
    assert data["proposed_snapshot"]["rent_amount"] == "18000.00"

    # The live listing must remain unchanged.
    db_session.refresh(listing)
    assert str(listing.rent_amount) == "15000.00"


def test_non_owner_cannot_update_listing_revision(
    client,
    db_session,
):
    owner, owner_headers = register_and_login(client, db_session)

    other_owner, other_owner_headers = register_and_login(
        client,
        db_session,
        phone_number="0912345679",
    )

    admin, admin_headers = create_admin_headers(db_session)

    property_type, area = create_listing_dependencies(db_session)

    # Create a listing as the first owner.
    listing = create_listing_for_submission(
        client,
        db_session,
        owner_headers,
        property_type,
        area,
    )

    # Approve the listing so it becomes eligible for revisions.
    listing.lifecycle_status = "pending_review"
    db_session.commit()

    approve_response = client.post(
        f"/listings/admin/{listing.id}/approve",
        headers=admin_headers,
    )
    assert approve_response.status_code == 200

    # The actual owner creates a revision.
    create_revision_response = client.post(
        f"/listings/{listing.id}/revisions",
        headers=owner_headers,
    )
    assert create_revision_response.status_code == 201

    revision_id = create_revision_response.json()["id"]

    # A different owner attempts to update that revision.
    response = client.patch(
        f"/listings/{listing.id}/revisions/{revision_id}",
        json={"rent_amount": "18000.00"},
        headers=other_owner_headers,
    )

    assert response.status_code == 404

    # Verify the live listing remains unchanged.
    db_session.refresh(listing)
    assert listing.rent_amount == Decimal("15000.00")


def test_owner_cannot_update_pending_revision(
    client,
    db_session,
):
    owner, owner_headers = register_and_login(client, db_session)
    admin, admin_headers = create_admin_headers(db_session)

    property_type, area = create_listing_dependencies(db_session)

    listing = create_listing_for_submission(
        client,
        db_session,
        owner_headers,
        property_type,
        area,
    )

    listing.lifecycle_status = "pending_review"
    db_session.commit()

    approve_response = client.post(
        f"/listings/admin/{listing.id}/approve",
        headers=admin_headers,
    )
    assert approve_response.status_code == 200

    create_response = client.post(
        f"/listings/{listing.id}/revisions",
        headers=owner_headers,
    )
    assert create_response.status_code == 201

    revision_id = create_response.json()["id"]

    # Submit the revision directly through the service for this state test.
    from app.modules.listings.service import submit_listing_revision

    submit_listing_revision(
        db=db_session,
        listing_id=listing.id,
        owner_id=owner.id,
        revision_id=UUID(revision_id),
    )

    response = client.patch(
        f"/listings/{listing.id}/revisions/{revision_id}",
        json={"rent_amount": "18000.00"},
        headers=owner_headers,
    )

    assert response.status_code == 409


def test_owner_can_submit_listing_revision(
    client,
    db_session,
):
    owner, owner_headers = register_and_login(client, db_session)
    admin, admin_headers = create_admin_headers(db_session)

    property_type, area = create_listing_dependencies(db_session)

    listing = create_listing_for_submission(
        client,
        db_session,
        owner_headers,
        property_type,
        area,
    )

    listing.lifecycle_status = "pending_review"
    db_session.commit()

    approve_response = client.post(
        f"/listings/admin/{listing.id}/approve",
        headers=admin_headers,
    )
    assert approve_response.status_code == 200

    create_response = client.post(
        f"/listings/{listing.id}/revisions",
        headers=owner_headers,
    )
    assert create_response.status_code == 201

    revision_id = create_response.json()["id"]

    update_response = client.patch(
        f"/listings/{listing.id}/revisions/{revision_id}",
        json={"rent_amount": "18000.00"},
        headers=owner_headers,
    )
    assert update_response.status_code == 200

    submit_response = client.post(
        f"/listings/{listing.id}/revisions/{revision_id}/submit",
        headers=owner_headers,
    )

    assert submit_response.status_code == 200
    assert submit_response.json()["status"] == "pending_review"

    db_session.refresh(listing)
    assert listing.rent_amount == Decimal("15000.00")


def test_non_owner_cannot_submit_listing_revision(
    client,
    db_session,
):
    owner, owner_headers = register_and_login(client, db_session)

    _, other_owner_headers = register_and_login(
        client,
        db_session,
        phone_number="0912345679",
    )

    _, admin_headers = create_admin_headers(db_session)

    property_type, area = create_listing_dependencies(db_session)

    listing = create_listing_for_submission(
        client,
        db_session,
        owner_headers,
        property_type,
        area,
    )

    listing.lifecycle_status = "pending_review"
    db_session.commit()

    approve_response = client.post(
        f"/listings/admin/{listing.id}/approve",
        headers=admin_headers,
    )
    assert approve_response.status_code == 200

    create_response = client.post(
        f"/listings/{listing.id}/revisions",
        headers=owner_headers,
    )
    assert create_response.status_code == 201

    revision_id = create_response.json()["id"]

    response = client.post(
        f"/listings/{listing.id}/revisions/{revision_id}/submit",
        headers=other_owner_headers,
    )

    assert response.status_code == 404


def test_owner_cannot_submit_listing_revision_twice(
    client,
    db_session,
):
    owner, owner_headers = register_and_login(client, db_session)
    _, admin_headers = create_admin_headers(db_session)

    property_type, area = create_listing_dependencies(db_session)

    listing = create_listing_for_submission(
        client,
        db_session,
        owner_headers,
        property_type,
        area,
    )

    listing.lifecycle_status = "pending_review"
    db_session.commit()

    approve_response = client.post(
        f"/listings/admin/{listing.id}/approve",
        headers=admin_headers,
    )
    assert approve_response.status_code == 200

    create_response = client.post(
        f"/listings/{listing.id}/revisions",
        headers=owner_headers,
    )
    assert create_response.status_code == 201

    revision_id = create_response.json()["id"]

    first_submit = client.post(
        f"/listings/{listing.id}/revisions/{revision_id}/submit",
        headers=owner_headers,
    )
    assert first_submit.status_code == 200
    assert first_submit.json()["status"] == "pending_review"

    second_submit = client.post(
        f"/listings/{listing.id}/revisions/{revision_id}/submit",
        headers=owner_headers,
    )

    assert second_submit.status_code == 409


def test_owner_can_get_listing_revision_history(
    client,
    db_session,
):
    owner, owner_headers = register_and_login(client, db_session)
    _, admin_headers = create_admin_headers(db_session)

    property_type, area = create_listing_dependencies(db_session)

    listing = create_listing_for_submission(
        client,
        db_session,
        owner_headers,
        property_type,
        area,
    )

    listing.lifecycle_status = "pending_review"
    db_session.commit()

    approve_response = client.post(
        f"/listings/admin/{listing.id}/approve",
        headers=admin_headers,
    )
    assert approve_response.status_code == 200

    create_response = client.post(
        f"/listings/{listing.id}/revisions",
        headers=owner_headers,
    )
    assert create_response.status_code == 201

    response = client.get(
        f"/listings/{listing.id}/revisions",
        headers=owner_headers,
    )

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["status"] == "draft"
    assert response.json()[0]["revision_number"] == 1


def test_owner_gets_empty_listing_revision_history(
    client,
    db_session,
):
    _, owner_headers = register_and_login(client, db_session)

    property_type, area = create_listing_dependencies(db_session)

    listing = create_listing_for_submission(
        client,
        db_session,
        owner_headers,
        property_type,
        area,
    )

    response = client.get(
        f"/listings/{listing.id}/revisions",
        headers=owner_headers,
    )

    assert response.status_code == 200
    assert response.json() == []


def test_non_owner_cannot_get_listing_revision_history(
    client,
    db_session,
):
    owner, owner_headers = register_and_login(client, db_session)

    _, other_owner_headers = register_and_login(
        client,
        db_session,
        phone_number="0912345679",
    )

    property_type, area = create_listing_dependencies(db_session)

    listing = create_listing_for_submission(
        client,
        db_session,
        owner_headers,
        property_type,
        area,
    )

    response = client.get(
        f"/listings/{listing.id}/revisions",
        headers=other_owner_headers,
    )

    assert response.status_code == 404


def test_owner_gets_listing_revision_history_newest_first(
    client,
    db_session,
):
    owner, owner_headers = register_and_login(client, db_session)

    property_type, area = create_listing_dependencies(db_session)

    listing = create_listing_for_submission(
        client,
        db_session,
        owner_headers,
        property_type,
        area,
    )

    first_update = client.patch(
        f"/listings/{listing.id}",
        json={"rent_amount": "16000.00"},
        headers=owner_headers,
    )
    assert first_update.status_code == 200

    second_update = client.patch(
        f"/listings/{listing.id}",
        json={"rent_amount": "17000.00"},
        headers=owner_headers,
    )
    assert second_update.status_code == 200

    response = client.get(
        f"/listings/{listing.id}/revisions",
        headers=owner_headers,
    )

    assert response.status_code == 200

    revisions = response.json()
    assert len(revisions) == 2
    assert [revision["revision_number"] for revision in revisions] == [2, 1]
    assert [revision["status"] for revision in revisions] == [
        "applied",
        "applied",
    ]


def test_admin_can_get_pending_listing_revisions(
    client,
    db_session,
):
    owner, owner_headers = register_and_login(client, db_session)
    _, admin_headers = create_admin_headers(db_session)

    property_type, area = create_listing_dependencies(db_session)

    listing = create_listing_for_submission(
        client,
        db_session,
        owner_headers,
        property_type,
        area,
    )

    listing.lifecycle_status = "pending_review"
    db_session.commit()

    approve_response = client.post(
        f"/listings/admin/{listing.id}/approve",
        headers=admin_headers,
    )
    assert approve_response.status_code == 200

    create_response = client.post(
        f"/listings/{listing.id}/revisions",
        headers=owner_headers,
    )
    assert create_response.status_code == 201

    revision_id = create_response.json()["id"]

    update_response = client.patch(
        f"/listings/{listing.id}/revisions/{revision_id}",
        json={"rent_amount": "18000.00"},
        headers=owner_headers,
    )
    assert update_response.status_code == 200

    submit_response = client.post(
        f"/listings/{listing.id}/revisions/{revision_id}/submit",
        headers=owner_headers,
    )
    assert submit_response.status_code == 200

    response = client.get(
        "/listings/admin/pending-revisions",
        headers=admin_headers,
    )

    assert response.status_code == 200

    revisions = response.json()
    assert len(revisions) == 1

    revision = revisions[0]
    assert revision["id"] == revision_id
    assert revision["listing_id"] == str(listing.id)
    assert revision["revision_number"] == 1
    assert revision["status"] == "pending_review"
    assert revision["owner"]["id"] == str(owner.id)
    assert Decimal(revision["current_snapshot"]["rent_amount"]) == Decimal("15000.00")
    assert Decimal(revision["proposed_snapshot"]["rent_amount"]) == Decimal("18000.00")


def create_listing_revision_for_admin_queue(
    client,
    db_session,
    owner_headers,
    admin_headers,
    property_type,
    area,
    status="pending_review",
    submitted_at=None,
):
    listing = create_listing_for_submission(
        client,
        db_session,
        owner_headers,
        property_type,
        area,
    )
    listing.lifecycle_status = "pending_review"
    db_session.commit()

    approval_response = client.post(
        f"/listings/admin/{listing.id}/approve",
        headers=admin_headers,
    )
    assert approval_response.status_code == 200

    create_response = client.post(
        f"/listings/{listing.id}/revisions",
        headers=owner_headers,
    )
    assert create_response.status_code == 201
    revision_id = UUID(create_response.json()["id"])

    if status != "draft":
        submit_response = client.post(
            f"/listings/{listing.id}/revisions/{revision_id}/submit",
            headers=owner_headers,
        )
        assert submit_response.status_code == 200

    revision = db_session.get(ListingRevision, revision_id)
    if status not in {"draft", "pending_review"}:
        revision.status = status
    if submitted_at is not None:
        revision.submitted_at = submitted_at
    db_session.commit()
    return revision


def test_non_admin_cannot_get_pending_listing_revisions(client, db_session):
    _, headers = register_and_login(client, db_session)

    response = client.get(
        "/listings/admin/pending-revisions",
        headers=headers,
    )

    assert response.status_code == 403


def test_pending_listing_revisions_excludes_non_pending_statuses(
    client,
    db_session,
):
    _, owner_headers = register_and_login(client, db_session)
    _, admin_headers = create_admin_headers(db_session)
    property_type, area = create_listing_dependencies(db_session)

    for revision_status in ("draft", "rejected", "applied"):
        create_listing_revision_for_admin_queue(
            client,
            db_session,
            owner_headers,
            admin_headers,
            property_type,
            area,
            status=revision_status,
        )

    response = client.get(
        "/listings/admin/pending-revisions",
        headers=admin_headers,
    )

    assert response.status_code == 200
    assert response.json() == []


def test_pending_listing_revisions_queue_returns_empty_list(client, db_session):
    _, admin_headers = create_admin_headers(db_session)

    response = client.get(
        "/listings/admin/pending-revisions",
        headers=admin_headers,
    )

    assert response.status_code == 200
    assert response.json() == []


def test_pending_listing_revisions_are_ordered_by_submission_time(
    client,
    db_session,
):
    _, owner_headers = register_and_login(client, db_session)
    _, admin_headers = create_admin_headers(db_session)
    property_type, area = create_listing_dependencies(db_session)

    newer_revision = create_listing_revision_for_admin_queue(
        client,
        db_session,
        owner_headers,
        admin_headers,
        property_type,
        area,
        submitted_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    older_revision = create_listing_revision_for_admin_queue(
        client,
        db_session,
        owner_headers,
        admin_headers,
        property_type,
        area,
        submitted_at=datetime(2026, 1, 1, tzinfo=UTC),
    )

    response = client.get(
        "/listings/admin/pending-revisions",
        headers=admin_headers,
    )

    assert response.status_code == 200
    assert [revision["id"] for revision in response.json()] == [
        str(older_revision.id),
        str(newer_revision.id),
    ]


def test_admin_can_approve_pending_listing_revision(client, db_session):
    _, owner_headers = register_and_login(client, db_session)
    _, admin_headers = create_admin_headers(db_session)
    property_type, area = create_listing_dependencies(db_session)
    revision = create_listing_revision_for_admin_queue(
        client,
        db_session,
        owner_headers,
        admin_headers,
        property_type,
        area,
    )

    response = client.post(
        f"/listings/admin/revisions/{revision.id}/approve",
        headers=admin_headers,
    )

    assert response.status_code == 200
    assert response.json()["id"] == str(revision.id)
    assert response.json()["status"] == "applied"


def test_admin_can_reject_pending_listing_revision(client, db_session):
    _, owner_headers = register_and_login(client, db_session)
    _, admin_headers = create_admin_headers(db_session)
    property_type, area = create_listing_dependencies(db_session)
    revision = create_listing_revision_for_admin_queue(
        client,
        db_session,
        owner_headers,
        admin_headers,
        property_type,
        area,
    )
    listing = db_session.get(Listing, revision.listing_id)
    revision.proposed_snapshot = {
        **revision.proposed_snapshot,
        "rent_amount": "18000.00",
    }
    db_session.commit()

    response = client.post(
        f"/listings/admin/revisions/{revision.id}/reject",
        headers=admin_headers,
        json={"reason": "  Please correct the details.  "},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "rejected"

    review = db_session.scalar(
        select(ListingRevisionReview).where(
            ListingRevisionReview.revision_id == revision.id
        )
    )
    assert review.reason == "Please correct the details."
    db_session.refresh(listing)
    assert listing.rent_amount == Decimal("15000.00")


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_non_admin_cannot_review_listing_revision(
    client,
    db_session,
    decision,
):
    _, owner_headers = register_and_login(client, db_session)
    _, admin_headers = create_admin_headers(db_session)
    property_type, area = create_listing_dependencies(db_session)
    revision = create_listing_revision_for_admin_queue(
        client,
        db_session,
        owner_headers,
        admin_headers,
        property_type,
        area,
    )
    request_kwargs = (
        {"json": {"reason": "Please revise the details."}}
        if decision == "reject"
        else {}
    )

    response = client.post(
        f"/listings/admin/revisions/{revision.id}/{decision}",
        headers=owner_headers,
        **request_kwargs,
    )

    assert response.status_code == 403


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_listing_revision_review_returns_404_for_unknown_revision(
    client,
    db_session,
    decision,
):
    _, admin_headers = create_admin_headers(db_session)
    request_kwargs = (
        {"json": {"reason": "Please revise the details."}}
        if decision == "reject"
        else {}
    )

    response = client.post(
        f"/listings/admin/revisions/{uuid4()}/{decision}",
        headers=admin_headers,
        **request_kwargs,
    )

    assert response.status_code == 404


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_listing_revision_review_rejects_non_pending_revision(
    client,
    db_session,
    decision,
):
    _, owner_headers = register_and_login(client, db_session)
    _, admin_headers = create_admin_headers(db_session)
    property_type, area = create_listing_dependencies(db_session)
    revision = create_listing_revision_for_admin_queue(
        client,
        db_session,
        owner_headers,
        admin_headers,
        property_type,
        area,
        status="draft",
    )
    request_kwargs = (
        {"json": {"reason": "Please revise the details."}}
        if decision == "reject"
        else {}
    )

    response = client.post(
        f"/listings/admin/revisions/{revision.id}/{decision}",
        headers=admin_headers,
        **request_kwargs,
    )

    assert response.status_code == 409


def test_stale_listing_revision_approval_returns_conflict_and_keeps_stale_state(
    client,
    db_session,
):
    _, owner_headers = register_and_login(client, db_session)
    _, admin_headers = create_admin_headers(db_session)
    property_type, area = create_listing_dependencies(db_session)
    revision = create_listing_revision_for_admin_queue(
        client,
        db_session,
        owner_headers,
        admin_headers,
        property_type,
        area,
    )
    listing = db_session.get(Listing, revision.listing_id)
    listing.content_version += 1
    db_session.commit()

    response = client.post(
        f"/listings/admin/revisions/{revision.id}/approve",
        headers=admin_headers,
    )

    assert response.status_code == 409
    db_session.refresh(revision)
    assert revision.status == "stale"
