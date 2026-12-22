from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)


class ListingFeePlanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    property_type_id: UUID
    town_id: UUID | None = None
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
    town_id: UUID | None
    version: int
    amount: Decimal
    currency: str
    validity_days: int
    is_active: bool
    created_at: datetime


class ContactAccessFeePlanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    currency: str = Field(default="ETB", pattern=r"^[A-Z]{3}$")
    access_duration_days: StrictInt = Field(default=5, gt=0)


class ContactAccessFeePlanStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: StrictBool


class ContactAccessFeePlanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    version: int
    amount: Decimal
    currency: str
    access_duration_days: int
    is_active: bool
    created_by: UUID
    created_at: datetime


class PromotionTypeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=50, pattern=r"^[a-z][a-z0-9_]*$")
    display_name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=2000)
    display_order: StrictInt = Field(default=0, ge=0)

    @field_validator("display_name")
    @classmethod
    def validate_display_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Display name cannot be blank.")
        return value


class PromotionTypeStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: StrictBool


class PromotionTypeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    display_name: str
    description: str | None
    display_order: int
    is_active: bool
    created_at: datetime


class PromotionPlanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    duration_days: StrictInt = Field(gt=0)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)


class PromotionPlanStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: StrictBool


class PromotionPlanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    promotion_type_id: UUID
    version: int
    duration_days: int
    amount: Decimal
    currency: str
    is_active: bool
    created_by: UUID
    created_at: datetime


class PromotionPaymentOrderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    promotion_plan_id: UUID


class OwnerContactResponse(BaseModel):
    full_name: str
    phone_number: str


class PaymentOrderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    listing_id: UUID


class PaymentOrderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    listing_id: UUID
    purchase_type: Literal[
        "listing_publication",
        "listing_contact_access",
        "listing_promotion",
    ]
    user_id: UUID
    fee_plan_id: UUID | None
    contact_access_fee_plan_id: UUID | None
    promotion_plan_id: UUID | None
    promotion_duration_days: int | None
    plan_version: int
    amount: Decimal
    currency: str
    validity_days: int | None
    access_duration_days: int | None
    status: str
    expires_at: datetime
    created_at: datetime


class PaymentConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payment_window_hours: StrictInt | None = Field(default=None, gt=0)
    max_payment_attempts: StrictInt | None = Field(default=None, gt=0)
    reason: str = Field(min_length=1, max_length=1000)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("A reason is required.")

        return value

    @model_validator(mode="after")
    def validate_settings(self):
        if self.payment_window_hours is None and self.max_payment_attempts is None:
            raise ValueError("At least one setting must be provided.")

        return self


class PaymentConfigResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    payment_window_hours: int
    max_payment_attempts: int
    updated_by: UUID | None
    updated_at: datetime


class PaymentConfigAuditResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    payment_window_hours_before: int
    payment_window_hours_after: int
    max_payment_attempts_before: int
    max_payment_attempts_after: int
    reason: str
    changed_by: UUID
    changed_at: datetime


class PaymentAttemptCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payment_method_id: UUID
    transaction_reference: str = Field(min_length=1, max_length=255)
    claimed_amount: Decimal = Field(
        gt=0,
        max_digits=12,
        decimal_places=2,
    )
    payer_name: str | None = Field(default=None, max_length=150)
    payer_phone: str = Field(min_length=1, max_length=30)

    @field_validator("transaction_reference", "payer_phone")
    @classmethod
    def strip_and_validate_required_strings(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("This field cannot be blank.")

        return value

    @field_validator("payer_name")
    @classmethod
    def normalize_payer_name(cls, value: str | None) -> str | None:
        if value is None:
            return None

        value = value.strip()
        return value or None


class PaymentAttemptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    payment_order_id: UUID
    payment_method_id: UUID
    transaction_reference: str
    claimed_amount: Decimal
    currency: str
    payer_name: str | None
    payer_phone: str
    status: str
    created_at: datetime


class PaymentAttemptConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verified_amount: Decimal = Field(
        gt=0,
        max_digits=12,
        decimal_places=2,
    )
    amount_mismatch_override: StrictBool = False
    reason: str | None = Field(default=None, max_length=1000)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None

        value = value.strip()
        return value or None


class PaymentAttemptReject(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=1000)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("A rejection reason is required.")

        return value


PaymentReconciliationStatus = Literal["pending", "confirmed", "rejected"]


class PaymentReconciliationAttemptResponse(BaseModel):
    id: UUID
    payment_order_id: UUID
    payment_method_id: UUID
    status: PaymentReconciliationStatus
    transaction_reference: str
    claimed_amount: Decimal
    currency: str
    payer_name: str | None
    payer_phone: str
    created_at: datetime


class PaymentReconciliationOrderResponse(BaseModel):
    id: UUID
    listing_id: UUID
    purchase_type: Literal[
        "listing_publication",
        "listing_contact_access",
        "listing_promotion",
    ]
    user_id: UUID
    status: str
    amount: Decimal
    currency: str
    expires_at: datetime
    created_at: datetime


class PaymentReconciliationMethodResponse(BaseModel):
    id: UUID
    name: str
    code: str


class PaymentReconciliationVerificationResponse(BaseModel):
    decision: Literal["confirmed", "rejected"]
    admin_id: UUID
    attempt_status_before: str
    attempt_status_after: str
    order_status_before: str
    order_status_after: str
    verified_amount: Decimal | None
    amount_mismatch_override: bool
    reason: str | None
    decided_at: datetime


class PaymentReconciliationRecordResponse(BaseModel):
    attempt: PaymentReconciliationAttemptResponse
    order: PaymentReconciliationOrderResponse
    payment_method: PaymentReconciliationMethodResponse
    verification: PaymentReconciliationVerificationResponse | None


class PaymentReconciliationStatusCounts(BaseModel):
    pending: int
    confirmed: int
    rejected: int


class PaymentReconciliationCurrencyTotals(BaseModel):
    currency: str
    claimed_amount: Decimal
    verified_amount: Decimal


class PaymentReconciliationSummary(BaseModel):
    counts_by_status: PaymentReconciliationStatusCounts
    amounts_by_currency: list[PaymentReconciliationCurrencyTotals]


class PaymentReconciliationPagination(BaseModel):
    limit: int
    offset: int
    total: int


class PaymentReconciliationResponse(BaseModel):
    items: list[PaymentReconciliationRecordResponse]
    pagination: PaymentReconciliationPagination
    summary: PaymentReconciliationSummary
