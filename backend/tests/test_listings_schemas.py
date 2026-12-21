from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.modules.listings.schemas import (
    ListingAvailabilityUpdate,
    ListingCreate,
    ListingRejectionRequest,
    ListingUpdate,
)


def valid_listing_data():
    return {
        "property_type_id": uuid4(),
        "area_id": uuid4(),
        "title": "Spacious apartment",
        "description_locale": "en",
        "rent_amount": Decimal("15000.00"),
        "rent_period": "monthly",
        "description": "Spacious apartment near the main road.",
    }


def test_listing_create_accepts_valid_data():
    data = valid_listing_data()

    listing = ListingCreate(**data)

    assert listing.property_type_id == data["property_type_id"]
    assert listing.area_id == data["area_id"]
    assert listing.title == data["title"]
    assert listing.description_locale == data["description_locale"]
    assert listing.rent_amount == Decimal("15000.00")
    assert listing.rent_period == "monthly"
    assert listing.description == data["description"]


@pytest.mark.parametrize("rent", ["0", "-100", "0.00"])
def test_listing_create_rejects_non_positive_rent(rent):
    data = valid_listing_data()
    data["rent_amount"] = rent

    with pytest.raises(ValidationError):
        ListingCreate(**data)


@pytest.mark.parametrize("description", ["", "   ", "\t", "\n"])
def test_listing_create_rejects_empty_description(description):
    data = valid_listing_data()
    data["description"] = description

    with pytest.raises(ValidationError):
        ListingCreate(**data)


def test_listing_create_accepts_optional_fields_as_missing():
    listing = ListingCreate(**valid_listing_data())

    assert listing.size_sqm is None
    assert listing.seating_capacity is None
    assert listing.location_detail is None


def test_listing_create_normalizes_empty_location_detail():
    data = valid_listing_data()
    data["location_detail"] = "   "

    listing = ListingCreate(**data)

    assert listing.location_detail is None


@pytest.mark.parametrize("field", ["owner_id", "status", "id"])
def test_listing_create_rejects_protected_fields(field):
    data = valid_listing_data()
    data[field] = str(uuid4()) if field != "status" else "active"

    with pytest.raises(ValidationError):
        ListingCreate(**data)


@pytest.mark.parametrize("size", ["0", "-10"])
def test_listing_create_rejects_non_positive_size(size):
    data = valid_listing_data()
    data["size_sqm"] = size

    with pytest.raises(ValidationError):
        ListingCreate(**data)


@pytest.mark.parametrize("capacity", [0, -5])
def test_listing_create_rejects_non_positive_seating_capacity(capacity):
    data = valid_listing_data()
    data["seating_capacity"] = capacity

    with pytest.raises(ValidationError):
        ListingCreate(**data)


def test_listing_create_normalizes_description():
    data = valid_listing_data()
    data["description"] = "  Spacious apartment.  "

    listing = ListingCreate(**data)

    assert listing.description == "Spacious apartment."


@pytest.mark.parametrize("title", ["", "   "])
def test_listing_create_rejects_empty_title(title):
    data = valid_listing_data()
    data["title"] = title

    with pytest.raises(ValidationError):
        ListingCreate(**data)


@pytest.mark.parametrize("locale", ["xx", "es", ""])
def test_listing_create_rejects_unsupported_description_locale(locale):
    data = valid_listing_data()
    data["description_locale"] = locale

    with pytest.raises(ValidationError):
        ListingCreate(**data)


@pytest.mark.parametrize("period", ["fortnightly", "decade", ""])
def test_listing_create_rejects_unsupported_rent_period(period):
    data = valid_listing_data()
    data["rent_period"] = period

    with pytest.raises(ValidationError):
        ListingCreate(**data)


def test_listing_update_accepts_partial_fields_and_normalizes_values():
    update = ListingUpdate(
        description="  Updated description.  ",
        location_detail="  Near the park  ",
    )

    assert update.model_dump(exclude_unset=True) == {
        "description": "Updated description.",
        "location_detail": "Near the park",
    }


def test_listing_update_rejects_empty_payload():
    with pytest.raises(ValidationError):
        ListingUpdate()


@pytest.mark.parametrize(
    "payload",
    [
        {"property_type_id": None},
        {"area_id": None},
        {"title": None},
        {"description_locale": "xx"},
        {"rent_amount": None},
        {"rent_period": None},
        {"description": None},
        {"description": "  "},
        {"rent_amount": "0"},
        {"size_sqm": "0"},
    ],
)
def test_listing_update_rejects_invalid_values(payload):
    with pytest.raises(ValidationError):
        ListingUpdate(**payload)


@pytest.mark.parametrize("availability_status", ["available", "rented", "unavailable"])
def test_listing_availability_update_accepts_supported_statuses(availability_status):
    update = ListingAvailabilityUpdate(availability_status=availability_status)

    assert update.availability_status == availability_status


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"availability_status": "pending"},
        {"availability_status": None},
        {"availability_status": "rented", "lifecycle_status": "published"},
    ],
)
def test_listing_availability_update_rejects_invalid_payloads(payload):
    with pytest.raises(ValidationError):
        ListingAvailabilityUpdate(**payload)


def test_listing_rejection_request_strips_reason():
    request = ListingRejectionRequest(reason="  Add clearer photos.  ")

    assert request.reason == "Add clearer photos."


@pytest.mark.parametrize("reason", ["", "   ", "\t\n"])
def test_listing_rejection_request_rejects_blank_reason(reason):
    with pytest.raises(ValidationError):
        ListingRejectionRequest(reason=reason)


def test_listing_rejection_request_enforces_maximum_reason_length():
    with pytest.raises(ValidationError):
        ListingRejectionRequest(reason="r" * 1001)


def test_listing_rejection_request_forbids_unexpected_fields():
    with pytest.raises(ValidationError):
        ListingRejectionRequest(reason="Add clearer photos.", extra="value")
