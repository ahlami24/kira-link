from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.database import get_db
from app.main import app
from app.modules.catalogue.models import (
    CategoryTranslation,
    PropertyCategory,
    PropertyType,
    PropertyTypeTranslation,
)
from app.modules.listings.models import Listing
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
    assert data["lifecycle_status"] == "pending_review"
    assert data["availability_status"] == "available"
    assert "id" in data
    assert "created_at" in data
    assert "updated_at" in data

    # Ownership is internal and must not be exposed in the response.
    assert "owner_id" not in data

    listing = db_session.scalar(select(Listing).where(Listing.id == UUID(data["id"])))
    assert listing is not None
    assert listing.owner_id == user.id
    assert listing.lifecycle_status == "pending_review"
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

    response = client.get("/listings")

    assert response.status_code == 200

    data = response.json()

    assert len(data) == 1
    assert data[0]["id"] == str(listing.id)
    assert data[0]["category"]["label"] == "Mana jireenyaa"
    assert data[0]["property_type"]["label"] == "Mana"
    assert data[0]["location"]["town"]["label"] == "Shashamane"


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

    response = client.get(f"/listings/{listing.id}")

    assert response.status_code == 200

    data = response.json()

    assert data["id"] == str(listing.id)
    assert Decimal(data["monthly_rent"]) == Decimal("15000.00")
    assert data["location_detail"] == "Near the main road"

    assert "owner_id" not in data
    assert "phone_number" not in data
    assert "password_hash" not in data
    assert "storage_key" not in data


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

    response = client.get("/listings/recently-rented")

    assert response.status_code == 200

    data = response.json()

    assert len(data) == 1
    assert data[0]["id"] == str(listing.id)


def test_public_listing_rejects_unsupported_locale(client):
    response = client.get("/listings?locale=fr")

    assert response.status_code == 422


def test_recently_rented_endpoint_is_not_treated_as_listing_id(client):
    response = client.get("/listings/recently-rented")

    assert response.status_code == 200
