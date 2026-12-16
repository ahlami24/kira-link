from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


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
