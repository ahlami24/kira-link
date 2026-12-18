from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

ListingLocale = Literal["om", "en", "am"]


class ListingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    property_type_id: UUID
    area_id: UUID

    monthly_rent: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    size_sqm: Decimal | None = Field(
        default=None,
        gt=0,
        max_digits=10,
        decimal_places=2,
    )
    seating_capacity: int | None = Field(default=None, gt=0)

    description: str = Field(min_length=1)
    location_detail: str | None = Field(default=None, max_length=255)

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("Description cannot be empty.")

        return value

    @field_validator("location_detail")
    @classmethod
    def normalize_location_detail(cls, value: str | None) -> str | None:
        if value is None:
            return None

        value = value.strip()

        return value or None


class ListingRejectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=1000)

    @field_validator("reason", mode="before")
    @classmethod
    def normalize_reason(cls, value: Any) -> Any:
        if not isinstance(value, str):
            return value

        value = value.strip()
        if not value:
            raise ValueError("Rejection reason cannot be blank.")

        return value


class ListingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    property_type_id: UUID
    area_id: UUID
    monthly_rent: Decimal
    size_sqm: Decimal | None
    seating_capacity: int | None
    description: str
    location_detail: str | None
    lifecycle_status: str
    availability_status: str
    created_at: datetime
    updated_at: datetime
    latest_review_decision: Literal["approved", "rejected"] | None = None
    rejection_reason: str | None = None


class ListingPhotoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    listing_id: UUID
    position: int
    created_at: datetime


class ListingPhotoReorderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    photo_ids: list[UUID] = Field(min_length=1)


class PublicCatalogueItem(BaseModel):
    id: UUID
    slug: str
    label: str


class PublicLocationItem(BaseModel):
    id: UUID
    slug: str
    label: str


class PublicListingLocation(BaseModel):
    town: PublicLocationItem
    neighborhood: PublicLocationItem
    area: PublicLocationItem


class PublicListingPhoto(BaseModel):
    id: UUID
    position: int
    url: str


class PublicListingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    monthly_rent: Decimal
    size_sqm: Decimal | None
    seating_capacity: int | None
    description: str
    location_detail: str | None

    category: PublicCatalogueItem
    property_type: PublicCatalogueItem
    location: PublicListingLocation
    photos: list[PublicListingPhoto]

    created_at: datetime


class AdminListingOwnerResponse(BaseModel):
    id: UUID
    full_name: str
    phone_number: str
    email: str | None


class AdminListingResponse(ListingResponse):
    owner: AdminListingOwnerResponse
    category: PublicCatalogueItem
    property_type: PublicCatalogueItem
    location: PublicListingLocation
    photos: list[PublicListingPhoto]
