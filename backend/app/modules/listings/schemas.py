from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
    model_validator,
)

ListingLocale = Literal["om", "en", "am"]
RentPeriod = Literal["hourly", "daily", "weekly", "monthly", "yearly"]
AvailabilityStatus = Literal["available", "rented", "unavailable"]


def _normalize_description(value: str | None) -> str:
    if value is None:
        raise ValueError("Description cannot be empty.")

    value = value.strip()
    if not value:
        raise ValueError("Description cannot be empty.")

    return value


def _normalize_location_detail(value: str | None) -> str | None:
    if value is None:
        return None

    value = value.strip()
    return value or None


class ListingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    property_type_id: UUID
    area_id: UUID
    title: str = Field(min_length=1, max_length=255)
    description_locale: ListingLocale

    rent_amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    rent_period: RentPeriod
    size_sqm: Decimal | None = Field(
        default=None,
        gt=0,
        max_digits=10,
        decimal_places=2,
    )
    seating_capacity: int | None = Field(default=None, gt=0)

    description: str = Field(min_length=1)
    dynamic_fields: dict[str, Any] = Field(default_factory=dict)
    location_detail: str | None = Field(default=None, max_length=255)

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str) -> str:
        return _normalize_description(value)

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A title is required.")
        return value

    @field_validator("location_detail")
    @classmethod
    def normalize_location_detail(cls, value: str | None) -> str | None:
        return _normalize_location_detail(value)


class ListingUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    property_type_id: UUID | None = None
    area_id: UUID | None = None
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description_locale: ListingLocale | None = None
    rent_amount: Decimal | None = Field(
        default=None,
        gt=0,
        max_digits=12,
        decimal_places=2,
    )
    rent_period: RentPeriod | None = None
    size_sqm: Decimal | None = Field(
        default=None,
        gt=0,
        max_digits=10,
        decimal_places=2,
    )
    seating_capacity: int | None = Field(default=None, gt=0)
    description: str | None = Field(default=None, min_length=1)
    dynamic_fields: dict[str, Any] | None = None
    location_detail: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def require_at_least_one_field(self) -> "ListingUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided.")

        return self

    @field_validator("dynamic_fields")
    @classmethod
    def reject_null_dynamic_fields(cls, value):
        if value is None:
            raise ValueError("Dynamic fields cannot be null.")
        return value

    @field_validator(
        "property_type_id",
        "area_id",
        "title",
        "description_locale",
        "rent_amount",
        "rent_period",
    )
    @classmethod
    def reject_null_required_fields(cls, value):
        if value is None:
            raise ValueError("This field cannot be null.")

        return value

    @field_validator("title")
    @classmethod
    def normalize_update_title(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("A title is required.")
        value = value.strip()
        if not value:
            raise ValueError("A title is required.")
        return value

    @field_validator("description")
    @classmethod
    def normalize_update_description(cls, value: str | None) -> str:
        return _normalize_description(value)

    @field_validator("location_detail")
    @classmethod
    def normalize_update_location_detail(
        cls,
        value: str | None,
    ) -> str | None:
        return _normalize_location_detail(value)


class ListingAvailabilityUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    availability_status: AvailabilityStatus


class ListingRevisionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    based_on_revision_id: UUID | None = None


class ListingRevisionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    listing_id: UUID
    revision_number: int
    supersedes_revision_id: UUID | None
    status: Literal["draft", "pending_review", "rejected", "stale", "applied"]
    base_listing_version: int
    snapshot_schema_version: int
    base_snapshot: dict[str, Any]
    proposed_snapshot: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    submitted_at: datetime | None
    decided_at: datetime | None
    stale_at: datetime | None
    stale_reason: str | None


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
    title: str
    description_locale: ListingLocale
    rent_amount: Decimal
    rent_period: RentPeriod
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
    dynamic_fields: dict[str, Any] = Field(default_factory=dict)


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


class PublicListingPromotion(BaseModel):
    code: str
    display_name: str
    expires_at: datetime


class PublicListingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    description_locale: ListingLocale
    rent_amount: Decimal
    rent_period: RentPeriod
    availability_status: AvailabilityStatus
    size_sqm: Decimal | None
    seating_capacity: int | None
    description: str
    location_detail: str | None

    category: PublicCatalogueItem
    property_type: PublicCatalogueItem
    location: PublicListingLocation
    photos: list[PublicListingPhoto]
    is_promoted: bool = False
    promotion: PublicListingPromotion | None = None
    created_at: datetime
    dynamic_fields: dict[str, Any] = Field(default_factory=dict)


class AdminListingOwnerResponse(BaseModel):
    id: UUID
    full_name: str
    phone_number: str
    email: str | None


class AdminListingRevisionResponse(BaseModel):
    id: UUID
    listing_id: UUID
    revision_number: int
    supersedes_revision_id: UUID | None
    status: Literal["pending_review"]
    base_listing_version: int
    snapshot_schema_version: int
    created_at: datetime
    submitted_at: datetime
    owner: AdminListingOwnerResponse
    current_snapshot: dict[str, Any]
    proposed_snapshot: dict[str, Any]


class AdminListingResponse(ListingResponse):
    owner: AdminListingOwnerResponse
    category: PublicCatalogueItem
    property_type: PublicCatalogueItem
    location: PublicListingLocation
    photos: list[PublicListingPhoto]


class ListingPhotoConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_photos: StrictInt = Field(gt=0)
    reason: str = Field(min_length=1, max_length=1000)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("A reason is required.")

        return value


class ListingPhotoConfigResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    max_photos: int
    updated_by: UUID | None
    updated_at: datetime
