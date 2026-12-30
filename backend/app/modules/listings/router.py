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
    AdminAuthorizer,
    get_current_admin,
    get_current_admin_for_mutation,
    get_current_user,
    get_optional_auth_session,
    get_optional_current_user,
    get_storage_backend,
    has_admin_access,
)
from app.modules.listings.photo_validation import (
    InvalidPhotoError,
    PhotoTooLargeError,
    UnsupportedPhotoFormatError,
    read_validated_photo,
)
from app.modules.listings.schemas import (
    AdminListingResponse,
    AdminListingRevisionResponse,
    ListingAvailabilityUpdate,
    ListingCreate,
    ListingLocale,
    ListingPhotoConfigResponse,
    ListingPhotoConfigUpdate,
    ListingPhotoReorderRequest,
    ListingPhotoResponse,
    ListingRejectionRequest,
    ListingResponse,
    ListingRevisionCreateRequest,
    ListingRevisionResponse,
    ListingUpdate,
    PublicListingResponse,
)
from app.modules.listings.service import (
    InsufficientListingPhotosError,
    InvalidAreaError,
    InvalidDynamicFieldValuesError,
    InvalidListingPhotoOrderError,
    InvalidListingReviewReasonError,
    InvalidListingRevisionReviewReasonError,
    InvalidPropertyTypeError,
    InvalidRentalPeriodError,
    InvalidSeatingCapacityError,
    ListingAvailabilityStateConflictError,
    ListingNotFoundError,
    ListingPhotoConfigMinimumError,
    ListingPhotoConfigNoChangesError,
    ListingPhotoConfigNotFoundError,
    ListingPhotoLimitExceededError,
    ListingPhotoNotFoundError,
    ListingPhotoStateConflictError,
    ListingReviewStateConflictError,
    ListingRevisionConflictError,
    ListingRevisionNotFoundError,
    ListingRevisionStateConflictError,
    ListingSubmissionStateConflictError,
    ListingUpdateStateConflictError,
    MissingTranslationError,
    approve_listing,
    approve_listing_revision,
    create_listing,
    create_listing_revision,
    delete_listing_photo,
    get_listing_id_for_revision,
    get_listing_photo,
    get_listing_photo_config,
    get_listing_revisions,
    get_owner_listings,
    get_pending_listing_revisions,
    get_pending_review_listings,
    get_public_listing,
    get_public_listings,
    get_recently_rented_listings,
    reject_listing,
    reject_listing_revision,
    reorder_listing_photos,
    replace_listing_photo,
    submit_listing_for_review,
    submit_listing_revision,
    update_listing,
    update_listing_availability,
    update_listing_photo_config,
    update_listing_revision,
    upload_listing_photo,
)
from app.modules.users.models import AuthSession, User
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
    locale: ListingLocale | None = Query(default=None),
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


@router.get(
    "/admin/pending-revisions",
    response_model=list[AdminListingRevisionResponse],
)
def list_pending_listing_revisions(
    db: Session = Depends(get_db),
    current_admin: User = Depends(get_current_admin),
):
    return get_pending_listing_revisions(db)


@router.post(
    "/admin/{listing_id}/approve",
    response_model=ListingResponse,
)
def approve_listing_endpoint(
    listing_id: UUID,
    db: Session = Depends(get_db),
    authorize_admin: AdminAuthorizer = Depends(get_current_admin_for_mutation),
):
    current_admin = authorize_admin()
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
    "/admin/revisions/{revision_id}/approve",
    response_model=ListingRevisionResponse,
)
def approve_listing_revision_endpoint(
    revision_id: UUID,
    db: Session = Depends(get_db),
    authorize_admin: AdminAuthorizer = Depends(get_current_admin_for_mutation),
):
    current_admin = authorize_admin()
    try:
        listing_id = get_listing_id_for_revision(db, revision_id)
        revision = approve_listing_revision(
            db,
            listing_id,
            revision_id,
            current_admin.id,
        )
        if revision.status == "stale":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Listing revision is stale.",
            )
        return revision
    except (ListingRevisionNotFoundError, ListingNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing or revision not found.",
        ) from exc
    except ListingRevisionStateConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except (InvalidPropertyTypeError, InvalidAreaError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except InvalidSeatingCapacityError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except InvalidRentalPeriodError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except InvalidDynamicFieldValuesError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.post(
    "/admin/revisions/{revision_id}/reject",
    response_model=ListingRevisionResponse,
)
def reject_listing_revision_endpoint(
    revision_id: UUID,
    rejection: ListingRejectionRequest,
    db: Session = Depends(get_db),
    authorize_admin: AdminAuthorizer = Depends(get_current_admin_for_mutation),
):
    current_admin = authorize_admin()
    try:
        listing_id = get_listing_id_for_revision(db, revision_id)
        return reject_listing_revision(
            db,
            listing_id,
            revision_id,
            current_admin.id,
            rejection.reason,
        )
    except (ListingRevisionNotFoundError, ListingNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing or revision not found.",
        ) from exc
    except ListingRevisionStateConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except InvalidListingRevisionReviewReasonError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.post(
    "/{listing_id}/revisions/{revision_id}/submit",
    response_model=ListingRevisionResponse,
)
def submit_listing_revision_endpoint(
    listing_id: UUID,
    revision_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return submit_listing_revision(
            db=db,
            listing_id=listing_id,
            owner_id=current_user.id,
            revision_id=revision_id,
        )
    except (ListingNotFoundError, ListingRevisionNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing or revision not found.",
        ) from exc
    except (
        ListingRevisionStateConflictError,
        ListingRevisionConflictError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except (InvalidPropertyTypeError, InvalidAreaError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except InvalidSeatingCapacityError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except InvalidRentalPeriodError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except InvalidDynamicFieldValuesError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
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
    authorize_admin: AdminAuthorizer = Depends(get_current_admin_for_mutation),
):
    current_admin = authorize_admin()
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
    locale: ListingLocale | None = Query(default=None),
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
    locale: ListingLocale | None = Query(default=None),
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
    except InvalidRentalPeriodError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except InvalidDynamicFieldValuesError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.post(
    "/{listing_id}/revisions",
    response_model=ListingRevisionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_listing_revision_endpoint(
    listing_id: UUID,
    revision_data: ListingRevisionCreateRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return create_listing_revision(
            db=db,
            listing_id=listing_id,
            owner_id=current_user.id,
            based_on_revision_id=(
                revision_data.based_on_revision_id if revision_data else None
            ),
        )
    except (ListingNotFoundError, ListingRevisionNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing or revision not found.",
        ) from exc
    except (
        ListingRevisionStateConflictError,
        ListingRevisionConflictError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.patch(
    "/{listing_id}/revisions/{revision_id}",
    response_model=ListingRevisionResponse,
)
def update_listing_revision_endpoint(
    listing_id: UUID,
    revision_id: UUID,
    listing_data: ListingUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return update_listing_revision(
            db=db,
            listing_id=listing_id,
            owner_id=current_user.id,
            revision_id=revision_id,
            listing_data=listing_data,
        )
    except (ListingNotFoundError, ListingRevisionNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing or revision not found.",
        ) from exc
    except (
        ListingRevisionStateConflictError,
        ListingRevisionConflictError,
    ) as exc:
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
    except InvalidDynamicFieldValuesError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get(
    "/{listing_id}/revisions",
    response_model=list[ListingRevisionResponse],
)
def get_listing_revisions_endpoint(
    listing_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return get_listing_revisions(
            db=db,
            listing_id=listing_id,
            owner_id=current_user.id,
        )
    except ListingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing not found.",
        ) from exc


@router.patch(
    "/{listing_id}/availability",
    response_model=ListingResponse,
)
def update_listing_availability_endpoint(
    listing_id: UUID,
    availability_update: ListingAvailabilityUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return update_listing_availability(
            db,
            listing_id,
            current_user.id,
            availability_update.availability_status,
        )
    except ListingNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing not found.",
        ) from exc
    except ListingAvailabilityStateConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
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
    except InvalidRentalPeriodError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except InvalidDynamicFieldValuesError as exc:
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
    except InvalidRentalPeriodError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except InvalidSeatingCapacityError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except InsufficientListingPhotosError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except InvalidDynamicFieldValuesError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get(
    "/admin/photo-config",
    response_model=ListingPhotoConfigResponse,
)
def get_admin_listing_photo_config(
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        return get_listing_photo_config(db)
    except ListingPhotoConfigNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing photo configuration not found.",
        ) from None


@router.patch(
    "/admin/photo-config",
    response_model=ListingPhotoConfigResponse,
)
def update_admin_listing_photo_config(
    payload: ListingPhotoConfigUpdate,
    db: Session = Depends(get_db),
    authorize_admin: AdminAuthorizer = Depends(get_current_admin_for_mutation),
):
    admin = authorize_admin()
    try:
        return update_listing_photo_config(
            db,
            max_photos=payload.max_photos,
            reason=payload.reason,
            admin_id=admin.id,
        )
    except ListingPhotoConfigNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing photo configuration not found.",
        ) from None
    except ListingPhotoConfigNoChangesError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The supplied maximum matches the current configuration.",
        ) from None
    except ListingPhotoConfigMinimumError as exc:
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
    except ListingPhotoConfigNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Listing photo configuration is unavailable.",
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
    auth_session: AuthSession | None = Depends(get_optional_auth_session),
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
                current_user is not None
                and has_admin_access(current_user, auth_session)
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
