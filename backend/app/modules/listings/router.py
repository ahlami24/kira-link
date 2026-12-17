from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.modules.listings.schemas import (
    ListingCreate,
    ListingLocale,
    ListingResponse,
    PublicListingResponse,
)
from app.modules.listings.service import (
    InvalidAreaError,
    InvalidPropertyTypeError,
    InvalidSeatingCapacityError,
    MissingTranslationError,
    create_listing,
    get_public_listing,
    get_public_listings,
    get_recently_rented_listings,
)
from app.modules.users.models import User

router = APIRouter(
    prefix="/listings",
    tags=["Listings"],
)


@router.get(
    "",
    response_model=list[PublicListingResponse],
)
def browse_listings(
    locale: ListingLocale = Query(default="om"),
    db: Session = Depends(get_db),
):
    try:
        return get_public_listings(db, locale)
    except MissingTranslationError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Public listing data is temporarily unavailable.",
        ) from exc


@router.get(
    "/recently-rented",
    response_model=list[PublicListingResponse],
)
def browse_recently_rented_listings(
    locale: ListingLocale = Query(default="om"),
    db: Session = Depends(get_db),
):
    try:
        return get_recently_rented_listings(db, locale)
    except MissingTranslationError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Public listing data is temporarily unavailable.",
        ) from exc


@router.get(
    "/{listing_id}",
    response_model=PublicListingResponse,
)
def get_listing_details(
    listing_id: UUID,
    locale: ListingLocale = Query(default="om"),
    db: Session = Depends(get_db),
):
    try:
        listing = get_public_listing(db, listing_id, locale)
    except MissingTranslationError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Public listing data is temporarily unavailable.",
        ) from exc

    if listing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing not found.",
        )

    return listing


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
