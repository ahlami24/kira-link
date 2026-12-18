from datetime import UTC, datetime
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
    PropertyTypeTranslation,
)
from app.modules.listings.models import Listing, ListingPhoto
from app.modules.locations.models import (
    Area,
    AreaTranslation,
    Neighborhood,
    NeighborhoodTranslation,
    Town,
    TownTranslation,
)
from app.modules.users.models import User


@pytest.fixture
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


def register_and_login(client, db_session):
    registration = client.post(
        "/auth/register",
        json={
            "full_name": "Listing Owner",
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    assert registration.status_code == 201

    login = client.post(
        "/auth/login",
        json={
            "phone_number": "0912345678",
            "password": "SecurePass123!",
        },
    )
    assert login.status_code == 200

    user = db_session.scalar(select(User).where(User.phone_number == "+251912345678"))

    return user, {"Authorization": f"Bearer {login.json()['access_token']}"}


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
        "monthly_rent": "15000.00",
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
    assert Decimal(data["monthly_rent"]) == Decimal("15000.00")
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
    owner, _ = register_and_login(client, db_session)
    property_type, area = create_listing_dependencies(db_session)
    listing = create_listing_for_submission(
        client,
        db_session,
        {"Authorization": f"Bearer {create_access_token(str(owner.id))}"},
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
    other_headers = {
        "Authorization": f"Bearer {create_access_token(str(other_user.id))}"
    }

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
        "monthly_rent": Decimal("15000.00"),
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
    assert Decimal(data["monthly_rent"]) == Decimal("15000.00")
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

    response = client.get(
        "/listings/admin/pending-review",
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json() == []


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
    assert data[0]["photos"] == [
        {
            "id": str(photo.id),
            "position": photo.position,
            "url": f"/listings/{listing.id}/photos/{photo.id}/file",
        }
        for photo in photos
    ]
    assert "storage_key" not in response.text


def test_public_listing_rejects_unsupported_locale(client):
    response = client.get("/listings?locale=fr")

    assert response.status_code == 422


def test_recently_rented_endpoint_is_not_treated_as_listing_id(client):
    response = client.get("/listings/recently-rented")

    assert response.status_code == 200
