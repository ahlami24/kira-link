from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import get_current_admin
from app.modules.payments import service
from app.modules.payments.schemas import (
    ListingFeePlanCreate,
    ListingFeePlanResponse,
    ListingFeePlanStatusUpdate,
)
from app.modules.users.models import User

router = APIRouter(tags=["Listing Fee Plans"])


@router.post(
    "/admin/listing-fee-plans",
    response_model=ListingFeePlanResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_listing_fee_plan(
    payload: ListingFeePlanCreate,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(get_current_admin)],
):
    try:
        return service.create_listing_fee_plan(
            db,
            property_type_id=payload.property_type_id,
            amount=payload.amount,
            currency=payload.currency,
            validity_days=payload.validity_days,
            admin_id=admin.id,
        )

    except service.PropertyTypeNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Property type not found.",
        ) from None

    except service.InactivePropertyTypeError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot create a fee plan for an inactive property type.",
        ) from None

    except service.ListingFeePlanConflictError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A listing fee plan conflict occurred.",
        ) from None


@router.get(
    "/admin/listing-fee-plans",
    response_model=list[ListingFeePlanResponse],
)
def list_listing_fee_plans(
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(get_current_admin)],
    property_type_id: UUID | None = None,
    is_active: bool | None = None,
):
    return service.list_listing_fee_plans(
        db,
        property_type_id=property_type_id,
        is_active=is_active,
    )


@router.get(
    "/admin/listing-fee-plans/{plan_id}",
    response_model=ListingFeePlanResponse,
)
def get_listing_fee_plan(
    plan_id: UUID,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(get_current_admin)],
):
    try:
        return service.get_listing_fee_plan(
            db,
            plan_id=plan_id,
        )

    except service.ListingFeePlanNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing fee plan not found.",
        ) from None


@router.patch(
    "/admin/listing-fee-plans/{plan_id}/status",
    response_model=ListingFeePlanResponse,
)
def update_listing_fee_plan_status(
    plan_id: UUID,
    payload: ListingFeePlanStatusUpdate,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(get_current_admin)],
):
    try:
        return service.update_listing_fee_plan_status(
            db,
            plan_id=plan_id,
            is_active=payload.is_active,
        )

    except service.ListingFeePlanNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing fee plan not found.",
        ) from None

    except service.PropertyTypeNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Property type not found.",
        ) from None

    except service.InactivePropertyTypeError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot activate a fee plan for an inactive property type.",
        ) from None

    except service.ListingFeePlanConflictError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A listing fee plan conflict occurred.",
        ) from None
