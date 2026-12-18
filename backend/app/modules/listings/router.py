from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import (
    get_current_admin,
    get_current_user,
    get_optional_current_user,
    get_storage_backend,
)
from app.modules.listings.photo_validation import (
    InvalidPhotoError,
    PhotoTooLargeError,
    UnsupportedPhotoFormatError,
    read_validated_photo,
)
from app.modules.listings.schemas import (
    AdminListingResponse,
    ListingCreate,
    ListingLocale,
    ListingPhotoReorderRequest,
    ListingPhotoResponse,
    ListingRejectionRequest,
    ListingResponse,
    ListingUpdate,
    PublicListingResponse,
)
from app.modules.listings.service import (
    InsufficientListingPhotosError,
    InvalidAreaError,
    InvalidListingPhotoOrderError,
    InvalidListingReviewReasonError,
    InvalidPropertyTypeError,
    InvalidSeatingCapacityError,
    ListingNotFoundError,
    ListingPhotoLimitExceededError,
    ListingPhotoNotFoundError,
    ListingPhotoStateConflictError,
    ListingReviewStateConflictError,
    ListingSubmissionStateConflictError,
    ListingUpdateStateConflictError,
    MissingTranslationError,
    approve_listing,
    create_listing,
    delete_listing_photo,
    get_listing_photo,
    get_owner_listings,
    get_pending_review_listings,
    get_public_listing,
    get_public_listings,
    get_recently_rented_listings,
    reject_listing,
    reorder_listing_photos,
    replace_listing_photo,
    submit_listing_for_review,
    update_listing,
    upload_listing_photo,
)
from app.modules.users.models import User
from app.shared.storage.base import StorageBackend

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
    "/admin/pending-review",
    response_model=list[AdminListingResponse],
)
def list_pending_review_listings(
    locale: ListingLocale = Query(default="om"),
    db: Session = Depends(get_db),
    current_admin: User = Depends(get_current_admin),
):
    try:
        return get_pending_review_listings(db, locale)
    except MissingTranslationError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Pending listing data is temporarily unavailable.",
        ) from exc


@router.post(
    "/admin/{listing_id}/approve",
    response_model=ListingResponse,
)
def approve_listing_endpoint(
    listing_id: UUID,
    db: Session = Depends(get_db),
    current_admin: User = Depends(get_current_admin),
):
    try:
        return approve_listing(db, listing_id, current_admin.id)
    except ListingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing not found.",
        ) from exc
    except ListingReviewStateConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.post(
    "/admin/{listing_id}/reject",
    response_model=ListingResponse,
)
def reject_listing_endpoint(
    listing_id: UUID,
    rejection: ListingRejectionRequest,
    db: Session = Depends(get_db),
    current_admin: User = Depends(get_current_admin),
):
    try:
        return reject_listing(
            db,
            listing_id,
            current_admin.id,
            rejection.reason,
        )
    except ListingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing not found.",
        ) from exc
    except ListingReviewStateConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except InvalidListingReviewReasonError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.put(
    "/{listing_id}/photos/{photo_id}",
    response_model=ListingPhotoResponse,
)
def replace_photo(
    listing_id: UUID,
    photo_id: UUID,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: StorageBackend = Depends(get_storage_backend),
):
    try:
        content = read_validated_photo(
            file.file,
            settings.MAX_PHOTO_SIZE_BYTES,
        )
    except PhotoTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(exc),
        ) from exc
    except UnsupportedPhotoFormatError as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=str(exc),
        ) from exc
    except InvalidPhotoError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    finally:
        file.file.close()

    try:
        return replace_listing_photo(
            db,
            listing_id,
            current_user.id,
            photo_id,
            content,
            storage,
        )
    except ListingPhotoNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing photo not found.",
        ) from exc
    except ListingPhotoStateConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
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
    "/mine",
    response_model=list[ListingResponse],
)
def list_my_listings(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return get_owner_listings(db, current_user.id)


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


@router.patch(
    "/{listing_id}",
    response_model=ListingResponse,
)
def update_existing_listing(
    listing_id: UUID,
    listing_data: ListingUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return update_listing(
            db,
            listing_id,
            current_user.id,
            listing_data,
        )
    except ListingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing not found.",
        ) from exc
    except ListingUpdateStateConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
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


@router.post(
    "/{listing_id}/submit",
    response_model=ListingResponse,
)
def submit_listing(
    listing_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return submit_listing_for_review(
            db,
            listing_id,
            current_user.id,
        )
    except ListingPhotoNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing not found.",
        ) from exc
    except ListingSubmissionStateConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except InsufficientListingPhotosError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.post(
    "/{listing_id}/photos",
    response_model=ListingPhotoResponse,
    status_code=status.HTTP_201_CREATED,
)
def upload_photo(
    listing_id: UUID,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: StorageBackend = Depends(get_storage_backend),
):
    try:
        content = read_validated_photo(
            file.file,
            settings.MAX_PHOTO_SIZE_BYTES,
        )
    except PhotoTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(exc),
        ) from exc
    except UnsupportedPhotoFormatError as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=str(exc),
        ) from exc
    except InvalidPhotoError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    finally:
        file.file.close()

    try:
        return upload_listing_photo(
            db,
            listing_id,
            current_user.id,
            content,
            storage,
        )
    except ListingPhotoNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing not found.",
        ) from exc
    except (ListingPhotoStateConflictError, ListingPhotoLimitExceededError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.patch(
    "/{listing_id}/photos/reorder",
    response_model=list[ListingPhotoResponse],
)
def reorder_photos(
    listing_id: UUID,
    reorder_request: ListingPhotoReorderRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return reorder_listing_photos(
            db,
            listing_id,
            current_user.id,
            reorder_request.photo_ids,
        )
    except ListingPhotoNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing not found.",
        ) from exc
    except ListingPhotoStateConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except InvalidListingPhotoOrderError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get(
    "/{listing_id}/photos/{photo_id}/file",
    response_class=Response,
)
def retrieve_photo_file(
    listing_id: UUID,
    photo_id: UUID,
    current_user: User | None = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
    storage: StorageBackend = Depends(get_storage_backend),
) -> Response:
    try:
        content, media_type = get_listing_photo(
            db,
            listing_id,
            photo_id,
            current_user.id if current_user is not None else None,
            storage,
            current_user_is_admin=(
                current_user.is_admin if current_user is not None else False
            ),
        )
    except ListingPhotoNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing photo not found.",
        ) from exc
    except (InvalidPhotoError, UnsupportedPhotoFormatError) as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Stored photo is unavailable.",
        ) from exc

    return Response(content=content, media_type=media_type)


@router.delete(
    "/{listing_id}/photos/{photo_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_photo(
    listing_id: UUID,
    photo_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: StorageBackend = Depends(get_storage_backend),
) -> None:
    try:
        delete_listing_photo(
            db,
            listing_id,
            photo_id,
            current_user.id,
            storage,
        )
    except ListingPhotoNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing photo not found.",
        ) from exc
    except ListingPhotoStateConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
