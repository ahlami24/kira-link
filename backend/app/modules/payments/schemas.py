from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool


class ListingFeePlanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    property_type_id: UUID
    amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    currency: str = Field(default="ETB", pattern=r"^[A-Z]{3}$")
    validity_days: int = Field(gt=0)


class ListingFeePlanStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: StrictBool


class ListingFeePlanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    property_type_id: UUID
    version: int
    amount: Decimal
    currency: str
    validity_days: int
    is_active: bool
    created_at: datetime


class PaymentOrderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    listing_id: UUID


class PaymentOrderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    listing_id: UUID
    user_id: UUID
    fee_plan_id: UUID
    plan_version: int
    amount: Decimal
    currency: str
    validity_days: int
    status: str
    expires_at: datetime
    created_at: datetime
