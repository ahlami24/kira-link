from typing import Annotated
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
from pydantic import AwareDatetime
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import (
    AdminAuthorizer,
    get_current_admin,
    get_current_admin_for_mutation,
    get_current_auth_session,
    get_current_user,
    get_storage_backend,
    has_admin_access,
)
from app.modules.payments import service
from app.modules.payments.evidence_validation import (
    InvalidPaymentEvidenceError,
    PaymentEvidenceTooLargeError,
    read_validated_payment_evidence,
)
from app.modules.payments.schemas import (
    ContactAccessFeePlanCreate,
    ContactAccessFeePlanResponse,
    ContactAccessFeePlanStatusUpdate,
    ListingFeePlanCreate,
    ListingFeePlanResponse,
    ListingFeePlanStatusUpdate,
    OwnerContactResponse,
    PaymentAttemptConfirm,
    PaymentAttemptCreate,
    PaymentAttemptReject,
    PaymentAttemptResponse,
    PaymentConfigResponse,
    PaymentConfigUpdate,
    PaymentOrderCreate,
    PaymentOrderResponse,
    PaymentReconciliationResponse,
    PaymentReconciliationStatus,
    PromotionPaymentOrderCreate,
    PromotionPlanCreate,
    PromotionPlanResponse,
    PromotionPlanStatusUpdate,
    PromotionTypeCreate,
    PromotionTypeResponse,
    PromotionTypeStatusUpdate,
)
from app.modules.promotions.models import PromotionType
from app.modules.users.models import AuthSession, User
from app.shared.storage.base import StorageBackend

router = APIRouter(tags=["Payments"])


@router.post(
    "/admin/listing-fee-plans",
    response_model=ListingFeePlanResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_listing_fee_plan(
    payload: ListingFeePlanCreate,
    db: Annotated[Session, Depends(get_db)],
    authorize_admin: Annotated[
        AdminAuthorizer, Depends(get_current_admin_for_mutation)
    ],
):
    admin = authorize_admin()
    try:
        return service.create_listing_fee_plan(
            db,
            property_type_id=payload.property_type_id,
            town_id=payload.town_id,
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

    except service.TownNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Town not found.",
        ) from None

    except service.InactiveTownError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot create a fee plan for an inactive town.",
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
    town_id: UUID | None = None,
    global_only: bool = False,
):
    if town_id is not None and global_only:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="town_id and global_only cannot be used together.",
        )

    return service.list_listing_fee_plans(
        db,
        property_type_id=property_type_id,
        is_active=is_active,
        town_id=town_id,
        global_only=global_only,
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
    authorize_admin: Annotated[
        AdminAuthorizer, Depends(get_current_admin_for_mutation)
    ],
):
    authorize_admin()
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


@router.post(
    "/admin/contact-access-fee-plans",
    response_model=ContactAccessFeePlanResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_contact_access_fee_plan(
    payload: ContactAccessFeePlanCreate,
    db: Annotated[Session, Depends(get_db)],
    authorize_admin: Annotated[
        AdminAuthorizer, Depends(get_current_admin_for_mutation)
    ],
):
    admin = authorize_admin()
    try:
        return service.create_contact_access_fee_plan(
            db,
            amount=payload.amount,
            currency=payload.currency,
            access_duration_days=payload.access_duration_days,
            admin_id=admin.id,
        )
    except service.ContactAccessFeePlanConflictError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A contact-access fee plan conflict occurred.",
        ) from None


@router.get(
    "/admin/contact-access-fee-plans",
    response_model=list[ContactAccessFeePlanResponse],
)
def list_contact_access_fee_plans(
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(get_current_admin)],
):
    return service.list_contact_access_fee_plans(db)


@router.patch(
    "/admin/contact-access-fee-plans/{plan_id}/status",
    response_model=ContactAccessFeePlanResponse,
)
def update_contact_access_fee_plan_status(
    plan_id: UUID,
    payload: ContactAccessFeePlanStatusUpdate,
    db: Annotated[Session, Depends(get_db)],
    authorize_admin: Annotated[
        AdminAuthorizer, Depends(get_current_admin_for_mutation)
    ],
):
    authorize_admin()
    try:
        return service.update_contact_access_fee_plan_status(
            db,
            plan_id=plan_id,
            is_active=payload.is_active,
        )
    except service.ContactAccessFeePlanNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Contact-access fee plan not found.",
        ) from None
    except service.ContactAccessFeePlanConflictError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A contact-access fee plan conflict occurred.",
        ) from None


@router.get(
    "/admin/payment-config",
    response_model=PaymentConfigResponse,
)
def get_payment_config(
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(get_current_admin)],
):
    try:
        return service.get_payment_config(db)

    except service.PaymentConfigNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment configuration not found.",
        ) from None


@router.patch(
    "/admin/payment-config",
    response_model=PaymentConfigResponse,
)
def update_payment_config(
    payload: PaymentConfigUpdate,
    db: Annotated[Session, Depends(get_db)],
    authorize_admin: Annotated[
        AdminAuthorizer, Depends(get_current_admin_for_mutation)
    ],
):
    admin = authorize_admin()
    try:
        return service.update_payment_config(
            db,
            payment_window_hours=payload.payment_window_hours,
            max_payment_attempts=payload.max_payment_attempts,
            reason=payload.reason,
            admin_id=admin.id,
        )

    except service.PaymentConfigNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment configuration not found.",
        ) from None

    except service.PaymentConfigNoChangesError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The supplied configuration matches the current settings.",
        ) from None


@router.get(
    "/admin/payment-reconciliation",
    response_model=PaymentReconciliationResponse,
)
def get_payment_reconciliation(
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(get_current_admin)],
    payment_method_id: UUID | None = None,
    status_filter: PaymentReconciliationStatus | None = Query(
        default=None,
        alias="status",
    ),
    created_from: AwareDatetime | None = None,
    created_before: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    try:
        return service.get_payment_reconciliation(
            db,
            payment_method_id=payment_method_id,
            status=status_filter,
            created_from=created_from,
            created_before=created_before,
            limit=limit,
            offset=offset,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from None


@router.post(
    "/listings/{listing_id}/promotion/payment-orders",
    response_model=PaymentOrderResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_promotion_payment_order(
    listing_id: UUID,
    payload: PromotionPaymentOrderCreate,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
):
    try:
        return service.create_promotion_payment_order(
            db,
            listing_id=listing_id,
            user_id=current_user.id,
            promotion_plan_id=payload.promotion_plan_id,
        )
    except service.ListingNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing not found.",
        ) from None
    except service.PromotionListingOwnershipError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the listing owner can purchase a promotion.",
        ) from None
    except service.PromotionListingNotEligibleError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This listing is not eligible for promotion.",
        ) from None
    except service.ActiveListingPromotionExistsError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This listing already has an active promotion.",
        ) from None
    except service.PromotionPaymentOrderConflictError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "An unexpired promotion payment order already exists for another plan."
            ),
        ) from None
    except service.PromotionPlanNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Promotion plan not found.",
        ) from None
    except service.PromotionPlanInactiveError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This promotion plan is inactive.",
        ) from None
    except service.PromotionTypeNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Promotion type not found.",
        ) from None
    except service.InactivePromotionTypeError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This promotion type is inactive.",
        ) from None
    except service.PaymentConfigNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Payment configuration is unavailable.",
        ) from None


@router.post(
    "/payment-orders",
    response_model=PaymentOrderResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_payment_order(
    payload: PaymentOrderCreate,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
):
    try:
        return service.create_payment_order(
            db,
            listing_id=payload.listing_id,
            user_id=current_user.id,
        )

    except service.ListingNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing not found.",
        ) from None

    except service.ListingOwnershipError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not own this listing.",
        ) from None

    except service.ListingNotEligibleError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This listing is not eligible for payment.",
        ) from None

    except service.PropertyTypeNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Property type not found.",
        ) from None

    except service.InactivePropertyTypeError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This listing's property type is inactive.",
        ) from None

    except service.ActiveListingFeePlanNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No active listing fee plan is available.",
        ) from None

    except service.ZeroFeePlanError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This listing has a zero-fee plan and does not require payment.",
        ) from None


@router.post(
    "/listings/{listing_id}/contact-access/payment-orders",
    response_model=PaymentOrderResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_contact_access_payment_order(
    listing_id: UUID,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
):
    try:
        return service.create_contact_access_payment_order(
            db,
            listing_id=listing_id,
            user_id=current_user.id,
        )
    except service.ListingNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing not found.",
        ) from None
    except service.ContactAccessSelfPurchaseError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot purchase access to your own contact details.",
        ) from None
    except service.ContactAccessAlreadyAvailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "Contact access is already available.",
                "expires_at": exc.expires_at.isoformat(),
            },
        ) from None
    except service.ContactAccessListingNotEligibleError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This listing is not eligible for contact-access purchases.",
        ) from None
    except service.ActiveContactAccessFeePlanNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No active contact-access fee plan is available.",
        ) from None
    except service.PaymentConfigNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Payment configuration is unavailable.",
        ) from None


@router.get(
    "/listings/{listing_id}/contact",
    response_model=OwnerContactResponse,
)
def get_listing_contact(
    listing_id: UUID,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
):
    try:
        owner = service.get_listing_contact(
            db,
            listing_id=listing_id,
            user_id=current_user.id,
        )
    except service.ListingNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing not found.",
        ) from None
    except service.ContactAccessUnavailableError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Active contact access is required for this listing.",
        ) from None

    return OwnerContactResponse(
        full_name=owner.full_name,
        phone_number=owner.phone_number,
    )


@router.post(
    "/payment-orders/{payment_order_id}/attempts",
    response_model=PaymentAttemptResponse,
    status_code=status.HTTP_201_CREATED,
)
def submit_payment_attempt(
    payment_order_id: UUID,
    payload: PaymentAttemptCreate,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
):
    try:
        return service.submit_payment_attempt(
            db,
            payment_order_id=payment_order_id,
            user_id=current_user.id,
            payment_method_id=payload.payment_method_id,
            transaction_reference=payload.transaction_reference,
            claimed_amount=payload.claimed_amount,
            payer_name=payload.payer_name,
            payer_phone=payload.payer_phone,
        )

    except service.PaymentOrderNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment order not found.",
        ) from None

    except service.PaymentOrderOwnershipError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not own this payment order.",
        ) from None

    except service.PaymentMethodNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment method not found.",
        ) from None

    except service.PaymentMethodInactiveError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This payment method is inactive.",
        ) from None

    except service.PaymentOrderExpiredError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This payment order has expired.",
        ) from None

    except service.PaymentOrderNotPayableError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This payment order cannot accept payment attempts.",
        ) from None

    except service.PendingPaymentAttemptExistsError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A pending payment attempt already exists.",
        ) from None

    except service.PaymentAttemptLimitExceededError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The maximum number of payment attempts has been reached.",
        ) from None

    except service.DuplicatePaymentReferenceError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This transaction reference has already been submitted.",
        ) from None

    except service.PaymentConfigNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Payment configuration is unavailable.",
        ) from None

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from None


@router.post(
    "/payment-attempts/{attempt_id}/evidence",
    response_model=PaymentAttemptResponse,
    status_code=status.HTTP_201_CREATED,
)
def upload_payment_attempt_evidence(
    attempt_id: UUID,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    storage: Annotated[StorageBackend, Depends(get_storage_backend)],
    file: UploadFile = File(...),
):
    try:
        content = read_validated_payment_evidence(
            file.file,
            file.filename or "",
            settings.MAX_PAYMENT_EVIDENCE_SIZE_BYTES,
        )

        return service.upload_payment_evidence(
            db,
            attempt_id=attempt_id,
            user_id=current_user.id,
            filename=file.filename or "",
            content=content,
            storage=storage,
        )

    except service.PaymentAttemptNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment attempt not found.",
        ) from None

    except service.PaymentAttemptOwnershipError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not own this payment attempt.",
        ) from None

    except service.PaymentAttemptNotPendingError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Evidence can only be uploaded for pending attempts.",
        ) from None

    except service.PaymentEvidenceAlreadyExistsError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Evidence has already been uploaded for this attempt.",
        ) from None

    except PaymentEvidenceTooLargeError:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Payment evidence exceeds the maximum allowed size.",
        ) from None

    except InvalidPaymentEvidenceError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid payment evidence file.",
        ) from None

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from None

    finally:
        file.file.close()


@router.get("/payment-attempts/{attempt_id}/evidence")
def get_payment_attempt_evidence(
    attempt_id: UUID,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    auth_session: Annotated[AuthSession, Depends(get_current_auth_session)],
    storage: Annotated[StorageBackend, Depends(get_storage_backend)],
):
    try:
        content, media_type = service.get_payment_evidence(
            db,
            attempt_id=attempt_id,
            user_id=current_user.id,
            is_admin=has_admin_access(current_user, auth_session),
            storage=storage,
        )

        return Response(
            content=content,
            media_type=media_type,
            headers={
                "Cache-Control": "private, no-store",
                "Content-Disposition": "attachment",
            },
        )

    except service.PaymentAttemptNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment attempt not found.",
        ) from None

    except service.PaymentAttemptOwnershipError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot access this payment evidence.",
        ) from None

    except service.PaymentEvidenceNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment evidence not found.",
        ) from None


@router.post(
    "/admin/payment-attempts/{attempt_id}/confirm",
    response_model=PaymentAttemptResponse,
)
def confirm_payment_attempt(
    attempt_id: UUID,
    payload: PaymentAttemptConfirm,
    db: Annotated[Session, Depends(get_db)],
    authorize_admin: Annotated[
        AdminAuthorizer, Depends(get_current_admin_for_mutation)
    ],
):
    admin = authorize_admin()
    try:
        return service.confirm_payment_attempt(
            db,
            attempt_id=attempt_id,
            verified_amount=payload.verified_amount,
            admin_id=admin.id,
            amount_mismatch_override=payload.amount_mismatch_override,
            reason=payload.reason,
        )

    except service.PaymentAttemptNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment attempt not found.",
        ) from None

    except service.PaymentAttemptNotPendingError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This payment attempt has already been decided.",
        ) from None

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from None


@router.post(
    "/admin/payment-attempts/{attempt_id}/reject",
    response_model=PaymentAttemptResponse,
)
def reject_payment_attempt(
    attempt_id: UUID,
    payload: PaymentAttemptReject,
    db: Annotated[Session, Depends(get_db)],
    authorize_admin: Annotated[
        AdminAuthorizer, Depends(get_current_admin_for_mutation)
    ],
):
    admin = authorize_admin()
    try:
        return service.reject_payment_attempt(
            db,
            attempt_id=attempt_id,
            admin_id=admin.id,
            reason=payload.reason,
        )

    except service.PaymentAttemptNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment attempt not found.",
        ) from None

    except service.PaymentAttemptNotPendingError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This payment attempt has already been decided.",
        ) from None

    except service.PaymentConfigNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Payment configuration is unavailable.",
        ) from None

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from None


@router.post(
    "/admin/promotion-types",
    response_model=PromotionTypeResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_promotion_type(
    payload: PromotionTypeCreate,
    db: Annotated[Session, Depends(get_db)],
    authorize_admin: Annotated[
        AdminAuthorizer, Depends(get_current_admin_for_mutation)
    ],
):
    admin = authorize_admin()
    try:
        return service.create_promotion_type(
            db,
            code=payload.code,
            display_name=payload.display_name,
            description=payload.description,
            display_order=payload.display_order,
            admin_id=admin.id,
        )
    except service.PromotionTypeConflictError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A promotion type with this code already exists.",
        ) from None


@router.get(
    "/admin/promotion-types",
    response_model=list[PromotionTypeResponse],
)
def list_admin_promotion_types(
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(get_current_admin)],
    is_active: bool | None = None,
):
    return service.list_promotion_types(db, is_active=is_active)


@router.patch(
    "/admin/promotion-types/{promotion_type_id}/status",
    response_model=PromotionTypeResponse,
)
def update_promotion_type_status(
    promotion_type_id: UUID,
    payload: PromotionTypeStatusUpdate,
    db: Annotated[Session, Depends(get_db)],
    authorize_admin: Annotated[
        AdminAuthorizer, Depends(get_current_admin_for_mutation)
    ],
):
    authorize_admin()
    try:
        return service.update_promotion_type_status(
            db,
            promotion_type_id=promotion_type_id,
            is_active=payload.is_active,
        )
    except service.PromotionTypeNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Promotion type not found.",
        ) from None


@router.post(
    "/admin/promotion-types/{promotion_type_id}/plans",
    response_model=PromotionPlanResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_promotion_plan(
    promotion_type_id: UUID,
    payload: PromotionPlanCreate,
    db: Annotated[Session, Depends(get_db)],
    authorize_admin: Annotated[
        AdminAuthorizer, Depends(get_current_admin_for_mutation)
    ],
):
    admin = authorize_admin()
    try:
        return service.create_promotion_plan(
            db,
            promotion_type_id=promotion_type_id,
            duration_days=payload.duration_days,
            amount=payload.amount,
            admin_id=admin.id,
        )
    except service.PromotionTypeNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Promotion type not found.",
        ) from None
    except service.InactivePromotionTypeError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot create a plan for an inactive promotion type.",
        ) from None
    except service.PromotionPlanConflictError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A promotion plan conflict occurred.",
        ) from None


@router.get(
    "/admin/promotion-plans",
    response_model=list[PromotionPlanResponse],
)
def list_admin_promotion_plans(
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(get_current_admin)],
    promotion_type_id: UUID | None = None,
    is_active: bool | None = None,
):
    return service.list_promotion_plans(
        db,
        promotion_type_id=promotion_type_id,
        is_active=is_active,
    )


@router.patch(
    "/admin/promotion-plans/{plan_id}/status",
    response_model=PromotionPlanResponse,
)
def update_promotion_plan_status(
    plan_id: UUID,
    payload: PromotionPlanStatusUpdate,
    db: Annotated[Session, Depends(get_db)],
    authorize_admin: Annotated[
        AdminAuthorizer, Depends(get_current_admin_for_mutation)
    ],
):
    authorize_admin()
    try:
        return service.update_promotion_plan_status(
            db,
            plan_id=plan_id,
            is_active=payload.is_active,
        )
    except service.PromotionPlanNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Promotion plan not found.",
        ) from None
    except service.PromotionTypeNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Promotion type not found.",
        ) from None
    except service.InactivePromotionTypeError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot activate a plan for an inactive promotion type.",
        ) from None
    except service.PromotionPlanConflictError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A promotion plan conflict occurred.",
        ) from None


@router.get(
    "/promotion-types",
    response_model=list[PromotionTypeResponse],
)
def list_public_promotion_types(
    db: Annotated[Session, Depends(get_db)],
):
    return service.list_promotion_types(db, is_active=True)


@router.get(
    "/promotion-types/{promotion_type_id}/plans",
    response_model=list[PromotionPlanResponse],
)
def list_public_promotion_plans(
    promotion_type_id: UUID,
    db: Annotated[Session, Depends(get_db)],
):
    promotion_type = db.scalar(
        select(PromotionType).where(
            PromotionType.id == promotion_type_id,
            PromotionType.is_active.is_(True),
        )
    )
    if promotion_type is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Promotion type not found.",
        )

    return service.list_promotion_plans(
        db,
        promotion_type_id=promotion_type_id,
        is_active=True,
    )
