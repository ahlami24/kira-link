import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.catalogue.models import PropertyType
from app.modules.listings.models import Listing
from app.modules.payments.models import (
    ListingFeePlan,
    PaymentAttempt,
    PaymentConfig,
    PaymentConfigAudit,
    PaymentDecisionAudit,
    PaymentMethod,
    PaymentOrder,
)
from app.shared.storage.base import StorageBackend

logger = logging.getLogger(__name__)


class PropertyTypeNotFoundError(Exception):
    pass


class InactivePropertyTypeError(Exception):
    pass


class ListingFeePlanConflictError(Exception):
    pass


class ListingFeePlanNotFoundError(Exception):
    pass


class ListingNotFoundError(Exception):
    pass


class ListingOwnershipError(Exception):
    pass


class ListingNotEligibleError(Exception):
    pass


class ActiveListingFeePlanNotFoundError(Exception):
    pass


class ZeroFeePlanError(Exception):
    pass


class PaymentConfigNotFoundError(Exception):
    pass


class PaymentConfigNoChangesError(Exception):
    pass


class PaymentOrderNotFoundError(Exception):
    pass


class PaymentOrderOwnershipError(Exception):
    pass


class PaymentOrderExpiredError(Exception):
    pass


class PaymentOrderNotPayableError(Exception):
    pass


class PaymentMethodNotFoundError(Exception):
    pass


class PaymentMethodInactiveError(Exception):
    pass


class PendingPaymentAttemptExistsError(Exception):
    pass


class PaymentAttemptLimitExceededError(Exception):
    pass


class DuplicatePaymentReferenceError(Exception):
    pass


class PaymentAttemptNotFoundError(Exception):
    pass


class PaymentAttemptOwnershipError(Exception):
    pass


class PaymentAttemptNotPendingError(Exception):
    pass


class PaymentEvidenceAlreadyExistsError(Exception):
    pass


class PaymentEvidenceNotFoundError(Exception):
    pass


def create_listing_fee_plan(
    db: Session,
    *,
    property_type_id: UUID,
    amount: Decimal,
    currency: str,
    validity_days: int,
    admin_id: UUID,
) -> ListingFeePlan:
    try:
        property_type = db.scalar(
            select(PropertyType)
            .where(PropertyType.id == property_type_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        if property_type is None:
            raise PropertyTypeNotFoundError

        if not property_type.is_active:
            raise InactivePropertyTypeError

        latest_version = db.scalar(
            select(func.max(ListingFeePlan.version)).where(
                ListingFeePlan.property_type_id == property_type_id
            )
        )

        next_version = (latest_version or 0) + 1

        active_plan = db.scalar(
            select(ListingFeePlan).where(
                ListingFeePlan.property_type_id == property_type_id,
                ListingFeePlan.is_active.is_(True),
            )
        )

        if active_plan is not None:
            active_plan.is_active = False
            db.flush()

        new_plan = ListingFeePlan(
            property_type_id=property_type_id,
            version=next_version,
            amount=amount,
            currency=currency,
            validity_days=validity_days,
            is_active=True,
            created_by=admin_id,
        )

        db.add(new_plan)
        db.commit()
        db.refresh(new_plan)

        return new_plan

    except (PropertyTypeNotFoundError, InactivePropertyTypeError):
        db.rollback()
        raise

    except IntegrityError as exc:
        db.rollback()
        raise ListingFeePlanConflictError from exc

    except Exception:
        db.rollback()
        raise


def create_payment_order(
    db: Session,
    *,
    listing_id: UUID,
    user_id: UUID,
) -> PaymentOrder:
    try:
        listing = db.scalar(
            select(Listing)
            .where(Listing.id == listing_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        if listing is None:
            raise ListingNotFoundError

        if listing.owner_id != user_id:
            raise ListingOwnershipError

        if listing.lifecycle_status != "approved_unpaid":
            raise ListingNotEligibleError

        property_type = db.scalar(
            select(PropertyType)
            .where(PropertyType.id == listing.property_type_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        if property_type is None:
            raise PropertyTypeNotFoundError

        if not property_type.is_active:
            raise InactivePropertyTypeError

        now = datetime.now(UTC)

        existing_order = db.scalar(
            select(PaymentOrder)
            .where(
                PaymentOrder.listing_id == listing_id,
                PaymentOrder.status.in_(["awaiting_payment", "payment_submitted"]),
            )
            .order_by(PaymentOrder.created_at.desc())
            .with_for_update()
        )

        if existing_order is not None:
            expires_at = existing_order.expires_at

            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=UTC)

            if expires_at > now:
                db.commit()
                db.refresh(existing_order)
                return existing_order

            existing_order.status = "expired"
            db.flush()

        payment_config = db.scalar(
            select(PaymentConfig)
            .where(PaymentConfig.id == 1)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        if payment_config is None:
            raise PaymentConfigNotFoundError

        fee_plan = db.scalar(
            select(ListingFeePlan)
            .where(
                ListingFeePlan.property_type_id == listing.property_type_id,
                ListingFeePlan.is_active.is_(True),
            )
            .with_for_update()
        )

        if fee_plan is None:
            raise ActiveListingFeePlanNotFoundError

        if fee_plan.amount == 0:
            raise ZeroFeePlanError

        order = PaymentOrder(
            listing_id=listing.id,
            user_id=user_id,
            fee_plan_id=fee_plan.id,
            plan_version=fee_plan.version,
            amount=fee_plan.amount,
            currency=fee_plan.currency,
            validity_days=fee_plan.validity_days,
            status="awaiting_payment",
            expires_at=now + timedelta(hours=payment_config.payment_window_hours),
        )

        db.add(order)
        db.commit()
        db.refresh(order)

        return order

    except (
        ListingNotFoundError,
        ListingOwnershipError,
        ListingNotEligibleError,
        PropertyTypeNotFoundError,
        InactivePropertyTypeError,
        ActiveListingFeePlanNotFoundError,
        ZeroFeePlanError,
        PaymentConfigNotFoundError,
    ):
        db.rollback()
        raise

    except Exception:
        db.rollback()
        raise


def list_listing_fee_plans(
    db: Session,
    *,
    property_type_id: UUID | None = None,
    is_active: bool | None = None,
) -> list[ListingFeePlan]:
    query = select(ListingFeePlan)

    if property_type_id is not None:
        query = query.where(ListingFeePlan.property_type_id == property_type_id)

    if is_active is not None:
        query = query.where(ListingFeePlan.is_active.is_(is_active))

    query = query.order_by(
        ListingFeePlan.created_at.desc(),
        ListingFeePlan.version.desc(),
    )

    return list(db.scalars(query).all())


def get_listing_fee_plan(
    db: Session,
    *,
    plan_id: UUID,
) -> ListingFeePlan:
    plan = db.get(ListingFeePlan, plan_id)

    if plan is None:
        raise ListingFeePlanNotFoundError

    return plan


def update_listing_fee_plan_status(
    db: Session,
    *,
    plan_id: UUID,
    is_active: bool,
) -> ListingFeePlan:
    try:
        plan = db.get(ListingFeePlan, plan_id)

        if plan is None:
            raise ListingFeePlanNotFoundError

        property_type = db.scalar(
            select(PropertyType)
            .where(PropertyType.id == plan.property_type_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        if property_type is None:
            raise PropertyTypeNotFoundError

        db.refresh(plan)

        if plan.is_active == is_active:
            return plan

        if is_active:
            if not property_type.is_active:
                raise InactivePropertyTypeError

            active_plan = db.scalar(
                select(ListingFeePlan).where(
                    ListingFeePlan.property_type_id == plan.property_type_id,
                    ListingFeePlan.is_active.is_(True),
                )
            )

            if active_plan is not None:
                active_plan.is_active = False
                db.flush()

        plan.is_active = is_active

        db.commit()
        db.refresh(plan)

        return plan

    except (
        ListingFeePlanNotFoundError,
        PropertyTypeNotFoundError,
        InactivePropertyTypeError,
    ):
        db.rollback()
        raise

    except IntegrityError as exc:
        db.rollback()
        raise ListingFeePlanConflictError from exc

    except Exception:
        db.rollback()
        raise


def get_payment_config(db: Session) -> PaymentConfig:
    config = db.get(PaymentConfig, 1)

    if config is None:
        raise PaymentConfigNotFoundError

    return config


def update_payment_config(
    db: Session,
    *,
    payment_window_hours: int | None,
    max_payment_attempts: int | None,
    reason: str,
    admin_id: UUID,
) -> PaymentConfig:
    try:
        config = db.scalar(
            select(PaymentConfig)
            .where(PaymentConfig.id == 1)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        if config is None:
            raise PaymentConfigNotFoundError

        new_window = (
            payment_window_hours
            if payment_window_hours is not None
            else config.payment_window_hours
        )

        new_attempts = (
            max_payment_attempts
            if max_payment_attempts is not None
            else config.max_payment_attempts
        )

        if (
            new_window == config.payment_window_hours
            and new_attempts == config.max_payment_attempts
        ):
            raise PaymentConfigNoChangesError

        if not reason.strip():
            raise ValueError("A reason is required for configuration changes.")

        audit = PaymentConfigAudit(
            payment_window_hours_before=config.payment_window_hours,
            payment_window_hours_after=new_window,
            max_payment_attempts_before=config.max_payment_attempts,
            max_payment_attempts_after=new_attempts,
            reason=reason.strip(),
            changed_by=admin_id,
        )

        config.payment_window_hours = new_window
        config.max_payment_attempts = new_attempts
        config.updated_by = admin_id

        db.add(audit)
        db.commit()
        db.refresh(config)

        return config

    except (
        PaymentConfigNotFoundError,
        PaymentConfigNoChangesError,
        ValueError,
    ):
        db.rollback()
        raise

    except Exception:
        db.rollback()
        raise


def submit_payment_attempt(
    db: Session,
    *,
    payment_order_id: UUID,
    user_id: UUID,
    payment_method_id: UUID,
    transaction_reference: str,
    claimed_amount: Decimal,
    payer_name: str | None,
    payer_phone: str,
) -> PaymentAttempt:
    try:
        order = db.scalar(
            select(PaymentOrder)
            .where(PaymentOrder.id == payment_order_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        if order is None:
            raise PaymentOrderNotFoundError

        if order.user_id != user_id:
            raise PaymentOrderOwnershipError

        pending_attempt = db.scalar(
            select(PaymentAttempt.id).where(
                PaymentAttempt.payment_order_id == payment_order_id,
                PaymentAttempt.status == "pending",
            )
        )

        if pending_attempt is not None:
            raise PendingPaymentAttemptExistsError

        if order.status != "awaiting_payment":
            raise PaymentOrderNotPayableError

        now = datetime.now(UTC)
        expires_at = order.expires_at

        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)

        if expires_at <= now:
            raise PaymentOrderExpiredError

        method = db.scalar(
            select(PaymentMethod).where(PaymentMethod.id == payment_method_id)
        )

        if method is None:
            raise PaymentMethodNotFoundError

        if not method.is_active:
            raise PaymentMethodInactiveError

        config = db.get(PaymentConfig, 1)

        if config is None:
            raise PaymentConfigNotFoundError

        attempt_count = db.scalar(
            select(func.count(PaymentAttempt.id)).where(
                PaymentAttempt.payment_order_id == payment_order_id
            )
        )

        if attempt_count >= config.max_payment_attempts:
            raise PaymentAttemptLimitExceededError

        normalized_reference = transaction_reference.strip().casefold()

        if not normalized_reference:
            raise ValueError("Transaction reference cannot be blank.")

        if claimed_amount <= 0:
            raise ValueError("Claimed amount must be positive.")

        normalized_phone = payer_phone.strip()

        if not normalized_phone:
            raise ValueError("Payer phone is required.")

        if len(normalized_phone) > 30:
            raise ValueError("Payer phone must not exceed 30 characters.")

        existing_reference = db.scalar(
            select(PaymentAttempt.id).where(
                PaymentAttempt.payment_method_id == payment_method_id,
                PaymentAttempt.normalized_reference == normalized_reference,
                PaymentAttempt.status != "rejected",
            )
        )

        if existing_reference is not None:
            raise DuplicatePaymentReferenceError

        attempt = PaymentAttempt(
            payment_order_id=order.id,
            payment_method_id=method.id,
            transaction_reference=transaction_reference.strip(),
            normalized_reference=normalized_reference,
            claimed_amount=claimed_amount,
            currency=order.currency,
            payer_name=payer_name.strip() if payer_name else None,
            payer_phone=normalized_phone,
            status="pending",
        )

        db.add(attempt)
        order.status = "payment_submitted"

        db.commit()
        db.refresh(attempt)

        return attempt

    except (
        PaymentOrderNotFoundError,
        PaymentOrderOwnershipError,
        PaymentOrderExpiredError,
        PaymentOrderNotPayableError,
        PaymentMethodNotFoundError,
        PaymentMethodInactiveError,
        PaymentConfigNotFoundError,
        PendingPaymentAttemptExistsError,
        PaymentAttemptLimitExceededError,
        DuplicatePaymentReferenceError,
        ValueError,
    ):
        db.rollback()
        raise

    except IntegrityError as exc:
        db.rollback()

        constraint_name = getattr(
            getattr(exc.orig, "diag", None),
            "constraint_name",
            None,
        )
        error_message = str(exc.orig)

        is_duplicate_reference = (
            constraint_name == "uq_payment_attempts_active_reference"
            or (
                "UNIQUE constraint failed: "
                "payment_attempts.payment_method_id, "
                "payment_attempts.normalized_reference" in error_message
            )
        )

        if is_duplicate_reference:
            raise DuplicatePaymentReferenceError from exc

        raise


def _get_locked_payment_attempt(
    db: Session,
    *,
    attempt_id: UUID,
) -> tuple[PaymentAttempt, PaymentOrder]:
    attempt = db.get(PaymentAttempt, attempt_id)

    if attempt is None:
        raise PaymentAttemptNotFoundError

    order = db.scalar(
        select(PaymentOrder)
        .where(PaymentOrder.id == attempt.payment_order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if order is None:
        raise PaymentAttemptNotFoundError

    attempt = db.scalar(
        select(PaymentAttempt)
        .where(PaymentAttempt.id == attempt_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if attempt is None:
        raise PaymentAttemptNotFoundError

    return attempt, order


def confirm_payment_attempt(
    db: Session,
    *,
    attempt_id: UUID,
    verified_amount: Decimal,
    admin_id: UUID,
    amount_mismatch_override: bool = False,
    reason: str | None = None,
) -> PaymentAttempt:
    try:
        attempt, order = _get_locked_payment_attempt(
            db,
            attempt_id=attempt_id,
        )

        if attempt.status != "pending":
            raise PaymentAttemptNotPendingError

        if order.status != "payment_submitted":
            raise PaymentOrderNotPayableError

        if verified_amount <= 0:
            raise ValueError("Verified amount must be positive.")

        normalized_reason = reason.strip() if reason else None
        amount_mismatch = verified_amount != order.amount

        if amount_mismatch and not amount_mismatch_override:
            raise ValueError("Verified amount does not match the payment order amount.")

        if amount_mismatch_override and not normalized_reason:
            raise ValueError("A reason is required when overriding an amount mismatch.")

        if amount_mismatch_override and not amount_mismatch:
            raise ValueError(
                "An amount mismatch override is only valid when amounts differ."
            )

        listing = db.scalar(
            select(Listing)
            .where(Listing.id == order.listing_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        if listing is None:
            raise ListingNotFoundError

        if listing.lifecycle_status != "approved_unpaid":
            raise ListingNotEligibleError

        now = datetime.now(UTC)

        attempt.status = "confirmed"
        attempt.verified_amount = verified_amount
        attempt.verified_by = admin_id
        attempt.verified_at = now
        attempt.rejection_reason = None

        order.status = "paid"

        listing.lifecycle_status = "published"
        listing.expires_at = now + timedelta(days=order.validity_days)

        audit = PaymentDecisionAudit(
            payment_attempt_id=attempt.id,
            payment_order_id=order.id,
            admin_id=admin_id,
            decision="confirmed",
            attempt_status_before="pending",
            attempt_status_after="confirmed",
            order_status_before="payment_submitted",
            order_status_after="paid",
            verified_amount=verified_amount,
            amount_mismatch_override=amount_mismatch_override,
            reason=normalized_reason,
        )

        db.add(audit)
        db.commit()
        db.refresh(attempt)

        return attempt

    except (
        PaymentAttemptNotFoundError,
        PaymentAttemptNotPendingError,
        PaymentOrderNotPayableError,
        ListingNotFoundError,
        ListingNotEligibleError,
        ValueError,
    ):
        db.rollback()
        raise

    except Exception:
        db.rollback()
        raise


def reject_payment_attempt(
    db: Session,
    *,
    attempt_id: UUID,
    admin_id: UUID,
    reason: str,
) -> PaymentAttempt:
    try:
        attempt, order = _get_locked_payment_attempt(
            db,
            attempt_id=attempt_id,
        )

        if attempt.status != "pending":
            raise PaymentAttemptNotPendingError

        if order.status != "payment_submitted":
            raise PaymentOrderNotPayableError

        normalized_reason = reason.strip() if reason else ""

        if not normalized_reason:
            raise ValueError("A rejection reason is required.")

        if len(normalized_reason) > 1000:
            raise ValueError("Rejection reason must not exceed 1000 characters.")

        config = db.scalar(
            select(PaymentConfig)
            .where(PaymentConfig.id == 1)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        if config is None:
            raise PaymentConfigNotFoundError

        now = datetime.now(UTC)
        expires_at = order.expires_at

        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)

        attempt_count = db.scalar(
            select(func.count(PaymentAttempt.id)).where(
                PaymentAttempt.payment_order_id == order.id
            )
        )

        attempt.status = "rejected"
        attempt.rejection_reason = normalized_reason
        attempt.verified_amount = None
        attempt.verified_by = admin_id
        attempt.verified_at = now

        if expires_at <= now or attempt_count >= config.max_payment_attempts:
            resulting_order_status = "expired"
        else:
            resulting_order_status = "awaiting_payment"

        order.status = resulting_order_status

        audit = PaymentDecisionAudit(
            payment_attempt_id=attempt.id,
            payment_order_id=order.id,
            admin_id=admin_id,
            decision="rejected",
            attempt_status_before="pending",
            attempt_status_after="rejected",
            order_status_before="payment_submitted",
            order_status_after=resulting_order_status,
            verified_amount=None,
            amount_mismatch_override=False,
            reason=normalized_reason,
        )

        db.add(audit)
        db.commit()
        db.refresh(attempt)

        return attempt

    except (
        PaymentAttemptNotFoundError,
        PaymentAttemptNotPendingError,
        PaymentOrderNotPayableError,
        PaymentConfigNotFoundError,
        ValueError,
    ):
        db.rollback()
        raise

    except Exception:
        db.rollback()
        raise


_PAYMENT_EVIDENCE_MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
}


def upload_payment_evidence(
    db: Session,
    *,
    attempt_id: UUID,
    user_id: UUID,
    filename: str,
    content: bytes,
    storage: StorageBackend,
) -> PaymentAttempt:
    storage_key = None
    storage_save_attempted = False
    database_commit_succeeded = False

    try:
        attempt = db.scalar(
            select(PaymentAttempt)
            .where(PaymentAttempt.id == attempt_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        if attempt is None:
            raise PaymentAttemptNotFoundError

        order = db.get(PaymentOrder, attempt.payment_order_id)

        if order is None:
            raise PaymentAttemptNotFoundError

        if order.user_id != user_id:
            raise PaymentAttemptOwnershipError

        if attempt.status != "pending":
            raise PaymentAttemptNotPendingError

        if attempt.evidence_storage_key is not None:
            raise PaymentEvidenceAlreadyExistsError

        extension = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

        if extension not in _PAYMENT_EVIDENCE_MEDIA_TYPES:
            raise ValueError("Unsupported payment evidence extension.")

        storage_key = f"payment-evidence/{attempt.id}/{uuid4()}{extension}"

        storage_save_attempted = True
        storage.save(storage_key, content)

        attempt.evidence_storage_key = storage_key

        db.commit()
        database_commit_succeeded = True
        db.refresh(attempt)

        return attempt

    except (
        PaymentAttemptNotFoundError,
        PaymentAttemptOwnershipError,
        PaymentAttemptNotPendingError,
        PaymentEvidenceAlreadyExistsError,
    ):
        db.rollback()
        raise

    except Exception:
        db.rollback()

        if (
            not database_commit_succeeded
            and storage_save_attempted
            and storage_key is not None
        ):
            try:
                storage.delete(storage_key)
            except Exception:
                logger.exception(
                    "Failed to clean up payment evidence storage object %s",
                    storage_key,
                )

        raise


def get_payment_evidence(
    db: Session,
    *,
    attempt_id: UUID,
    user_id: UUID,
    is_admin: bool,
    storage: StorageBackend,
) -> tuple[bytes, str]:
    attempt = db.get(PaymentAttempt, attempt_id)

    if attempt is None:
        raise PaymentAttemptNotFoundError

    order = db.get(PaymentOrder, attempt.payment_order_id)

    if order is None:
        raise PaymentAttemptNotFoundError

    if not is_admin and order.user_id != user_id:
        raise PaymentAttemptOwnershipError

    storage_key = attempt.evidence_storage_key

    if storage_key is None:
        raise PaymentEvidenceNotFoundError

    extension = "." + storage_key.rsplit(".", 1)[-1].lower()
    media_type = _PAYMENT_EVIDENCE_MEDIA_TYPES.get(extension)

    if media_type is None:
        raise PaymentEvidenceNotFoundError

    try:
        content = storage.read(storage_key)
    except FileNotFoundError:
        raise PaymentEvidenceNotFoundError from None

    return content, media_type
