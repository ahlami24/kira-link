from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.modules.listings.schemas import ListingCreate, ListingResponse
from app.modules.listings.service import (
    InvalidAreaError,
    InvalidPropertyTypeError,
    InvalidSeatingCapacityError,
    create_listing,
)
from app.modules.users.models import User

router = APIRouter(
    prefix="/listings",
    tags=["Listings"],
)


@router.post(
    "",
    response_model=ListingResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_new_listing(
    listing_data: ListingCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return create_listing(
            db,
            current_user.id,
            listing_data,
        )
    except InvalidPropertyTypeError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except InvalidAreaError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except InvalidSeatingCapacityError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
