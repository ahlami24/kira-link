import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.catalogue.models import PropertyType
from app.modules.listings.models import Listing
from app.modules.locations.models import Area, Neighborhood, Town
from app.modules.payments.models import (
    ContactAccess,
    ContactAccessFeePlan,
    ListingFeePlan,
    PaymentAttempt,
    PaymentConfig,
    PaymentConfigAudit,
    PaymentDecisionAudit,
    PaymentMethod,
    PaymentOrder,
)
from app.modules.payments.schemas import (
    PaymentReconciliationAttemptResponse,
    PaymentReconciliationCurrencyTotals,
    PaymentReconciliationMethodResponse,
    PaymentReconciliationOrderResponse,
    PaymentReconciliationPagination,
    PaymentReconciliationRecordResponse,
    PaymentReconciliationResponse,
    PaymentReconciliationStatusCounts,
    PaymentReconciliationSummary,
    PaymentReconciliationVerificationResponse,
)
from app.modules.promotions.models import (
    ListingPromotion,
    PromotionPlan,
    PromotionType,
)
from app.modules.users.models import User
from app.shared.storage.base import StorageBackend

logger = logging.getLogger(__name__)


class PropertyTypeNotFoundError(Exception):
    pass


class InactivePropertyTypeError(Exception):
    pass


class TownNotFoundError(Exception):
    pass


class InactiveTownError(Exception):
    pass


class ListingFeePlanConflictError(Exception):
    pass


class ListingFeePlanNotFoundError(Exception):
    pass


class ContactAccessFeePlanNotFoundError(Exception):
    pass


class ContactAccessFeePlanConflictError(Exception):
    pass


class ActiveContactAccessFeePlanNotFoundError(Exception):
    pass


class ContactAccessAlreadyAvailableError(Exception):
    def __init__(self, expires_at: datetime):
        self.expires_at = expires_at


class ContactAccessUnavailableError(Exception):
    pass


class ContactAccessSelfPurchaseError(Exception):
    pass


class ContactAccessListingNotEligibleError(Exception):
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


class PromotionTypeNotFoundError(Exception):
    pass


class PromotionTypeConflictError(Exception):
    pass


class InactivePromotionTypeError(Exception):
    pass


class PromotionPlanNotFoundError(Exception):
    pass


class PromotionPlanConflictError(Exception):
    pass


class PromotionListingNotEligibleError(Exception):
    pass


class ActiveListingPromotionExistsError(Exception):
    pass


class PromotionListingOwnershipError(Exception):
    pass


class PromotionPlanInactiveError(Exception):
    pass


class PromotionPaymentOrderConflictError(Exception):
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


def _is_contact_access_listing_eligible(
    listing: Listing,
    now: datetime,
) -> bool:
    if (
        listing.lifecycle_status != "published"
        or listing.availability_status != "available"
    ):
        return False

    expires_at = listing.expires_at
    if expires_at is not None:
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at <= now:
            return False

    hold_expires_at = listing.hold_expires_at
    if hold_expires_at is not None:
        if hold_expires_at.tzinfo is None:
            hold_expires_at = hold_expires_at.replace(tzinfo=UTC)
        if hold_expires_at > now:
            return False

    return True


def create_listing_fee_plan(
    db: Session,
    *,
    property_type_id: UUID,
    amount: Decimal,
    currency: str,
    validity_days: int,
    admin_id: UUID,
    town_id: UUID | None = None,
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

        if town_id is not None:
            town = db.scalar(
                select(Town)
                .where(Town.id == town_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )

            if town is None:
                raise TownNotFoundError

            if not town.is_active:
                raise InactiveTownError

        scope_condition = (
            ListingFeePlan.town_id.is_(None)
            if town_id is None
            else ListingFeePlan.town_id == town_id
        )

        latest_version = db.scalar(
            select(func.max(ListingFeePlan.version)).where(
                ListingFeePlan.property_type_id == property_type_id,
                scope_condition,
            )
        )

        next_version = (latest_version or 0) + 1

        active_plan = db.scalar(
            select(ListingFeePlan).where(
                ListingFeePlan.property_type_id == property_type_id,
                scope_condition,
                ListingFeePlan.is_active.is_(True),
            )
        )

        if active_plan is not None:
            active_plan.is_active = False
            db.flush()

        new_plan = ListingFeePlan(
            property_type_id=property_type_id,
            town_id=town_id,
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

    except (
        PropertyTypeNotFoundError,
        InactivePropertyTypeError,
        TownNotFoundError,
        InactiveTownError,
    ):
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
                PaymentOrder.purchase_type == "listing_publication",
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

        town_id = db.scalar(
            select(Town.id)
            .select_from(Area)
            .join(Neighborhood, Area.neighborhood_id == Neighborhood.id)
            .join(Town, Neighborhood.town_id == Town.id)
            .where(Area.id == listing.area_id)
        )

        fee_plan = None
        if town_id is not None:
            fee_plan = db.scalar(
                select(ListingFeePlan)
                .where(
                    ListingFeePlan.property_type_id == listing.property_type_id,
                    ListingFeePlan.town_id == town_id,
                    ListingFeePlan.is_active.is_(True),
                )
                .with_for_update()
            )

        if fee_plan is None:
            fee_plan = db.scalar(
                select(ListingFeePlan)
                .where(
                    ListingFeePlan.property_type_id == listing.property_type_id,
                    ListingFeePlan.town_id.is_(None),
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
            purchase_type="listing_publication",
            user_id=user_id,
            fee_plan_id=fee_plan.id,
            contact_access_fee_plan_id=None,
            plan_version=fee_plan.version,
            amount=fee_plan.amount,
            currency=fee_plan.currency,
            validity_days=fee_plan.validity_days,
            access_duration_days=None,
            status="awaiting_payment",
            expires_at=now + timedelta(hours=payment_config.payment_window_hours),
            promotion_plan_id=None,
            promotion_duration_days=None,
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


def create_contact_access_payment_order(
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

        if listing.owner_id == user_id:
            raise ContactAccessSelfPurchaseError

        now = datetime.now(UTC)
        active_access = db.scalar(
            select(ContactAccess)
            .where(
                ContactAccess.user_id == user_id,
                ContactAccess.listing_id == listing_id,
                ContactAccess.expires_at > now,
            )
            .order_by(ContactAccess.expires_at.desc())
            .with_for_update()
        )
        if active_access is not None:
            expires_at = active_access.expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=UTC)
            raise ContactAccessAlreadyAvailableError(expires_at)

        if not _is_contact_access_listing_eligible(listing, now):
            raise ContactAccessListingNotEligibleError

        existing_order = db.scalar(
            select(PaymentOrder)
            .where(
                PaymentOrder.purchase_type == "listing_contact_access",
                PaymentOrder.listing_id == listing_id,
                PaymentOrder.user_id == user_id,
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
            select(ContactAccessFeePlan)
            .where(ContactAccessFeePlan.is_active.is_(True))
            .with_for_update()
        )
        if fee_plan is None:
            raise ActiveContactAccessFeePlanNotFoundError

        order = PaymentOrder(
            listing_id=listing.id,
            purchase_type="listing_contact_access",
            user_id=user_id,
            fee_plan_id=None,
            contact_access_fee_plan_id=fee_plan.id,
            promotion_plan_id=None,
            promotion_duration_days=None,
            plan_version=fee_plan.version,
            amount=fee_plan.amount,
            currency=fee_plan.currency,
            validity_days=None,
            access_duration_days=fee_plan.access_duration_days,
            status="awaiting_payment",
            expires_at=now + timedelta(hours=payment_config.payment_window_hours),
        )
        db.add(order)
        db.commit()
        db.refresh(order)
        return order

    except (
        ListingNotFoundError,
        ContactAccessSelfPurchaseError,
        ContactAccessAlreadyAvailableError,
        ContactAccessListingNotEligibleError,
        PaymentConfigNotFoundError,
        ActiveContactAccessFeePlanNotFoundError,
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
    town_id: UUID | None = None,
    global_only: bool = False,
) -> list[ListingFeePlan]:
    query = select(ListingFeePlan)

    if property_type_id is not None:
        query = query.where(ListingFeePlan.property_type_id == property_type_id)

    if is_active is not None:
        query = query.where(ListingFeePlan.is_active.is_(is_active))

    if town_id is not None:
        query = query.where(ListingFeePlan.town_id == town_id)
    elif global_only:
        query = query.where(ListingFeePlan.town_id.is_(None))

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
                    ListingFeePlan.town_id == plan.town_id,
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


def create_contact_access_fee_plan(
    db: Session,
    *,
    amount: Decimal,
    currency: str,
    access_duration_days: int,
    admin_id: UUID,
) -> ContactAccessFeePlan:
    try:
        latest_version = db.scalar(select(func.max(ContactAccessFeePlan.version)))
        active_plan = db.scalar(
            select(ContactAccessFeePlan)
            .where(ContactAccessFeePlan.is_active.is_(True))
            .with_for_update()
        )

        if active_plan is not None:
            active_plan.is_active = False
            db.flush()

        plan = ContactAccessFeePlan(
            version=(latest_version or 0) + 1,
            amount=amount,
            currency=currency,
            access_duration_days=access_duration_days,
            is_active=True,
            created_by=admin_id,
        )
        db.add(plan)
        db.commit()
        db.refresh(plan)
        return plan

    except IntegrityError as exc:
        db.rollback()
        raise ContactAccessFeePlanConflictError from exc

    except Exception:
        db.rollback()
        raise


def list_contact_access_fee_plans(db: Session) -> list[ContactAccessFeePlan]:
    return list(
        db.scalars(
            select(ContactAccessFeePlan).order_by(ContactAccessFeePlan.version.desc())
        ).all()
    )


def update_contact_access_fee_plan_status(
    db: Session,
    *,
    plan_id: UUID,
    is_active: bool,
) -> ContactAccessFeePlan:
    try:
        plan = db.scalar(
            select(ContactAccessFeePlan)
            .where(ContactAccessFeePlan.id == plan_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if plan is None:
            raise ContactAccessFeePlanNotFoundError

        if plan.is_active == is_active:
            return plan

        if is_active:
            active_plan = db.scalar(
                select(ContactAccessFeePlan)
                .where(
                    ContactAccessFeePlan.is_active.is_(True),
                    ContactAccessFeePlan.id != plan.id,
                )
                .with_for_update()
            )
            if active_plan is not None:
                active_plan.is_active = False
                db.flush()

        plan.is_active = is_active
        db.commit()
        db.refresh(plan)
        return plan

    except ContactAccessFeePlanNotFoundError:
        db.rollback()
        raise

    except IntegrityError as exc:
        db.rollback()
        raise ContactAccessFeePlanConflictError from exc

    except Exception:
        db.rollback()
        raise


def create_promotion_payment_order(
    db: Session,
    *,
    listing_id: UUID,
    user_id: UUID,
    promotion_plan_id: UUID,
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
            raise PromotionListingOwnershipError

        now = datetime.now(UTC)

        if not _is_contact_access_listing_eligible(listing, now):
            raise PromotionListingNotEligibleError

        active_promotions = list(
            db.scalars(
                select(ListingPromotion)
                .where(
                    ListingPromotion.listing_id == listing_id,
                    ListingPromotion.status == "active",
                )
                .with_for_update()
            ).all()
        )

        for promotion in active_promotions:
            expires_at = promotion.expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=UTC)

            if expires_at <= now:
                promotion.status = "expired"
            else:
                raise ActiveListingPromotionExistsError

        db.flush()

        existing_order = db.scalar(
            select(PaymentOrder)
            .where(
                PaymentOrder.purchase_type == "listing_promotion",
                PaymentOrder.listing_id == listing_id,
                PaymentOrder.user_id == user_id,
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
                if existing_order.promotion_plan_id != promotion_plan_id:
                    raise PromotionPaymentOrderConflictError

                db.commit()
                db.refresh(existing_order)
                return existing_order

            existing_order.status = "expired"
            db.flush()

        plan = db.scalar(
            select(PromotionPlan)
            .where(PromotionPlan.id == promotion_plan_id)
            .with_for_update()
        )
        if plan is None:
            raise PromotionPlanNotFoundError
        if not plan.is_active:
            raise PromotionPlanInactiveError

        promotion_type = db.scalar(
            select(PromotionType).where(PromotionType.id == plan.promotion_type_id)
        )
        if promotion_type is None:
            raise PromotionTypeNotFoundError
        if not promotion_type.is_active:
            raise InactivePromotionTypeError

        payment_config = db.scalar(
            select(PaymentConfig)
            .where(PaymentConfig.id == 1)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if payment_config is None:
            raise PaymentConfigNotFoundError

        order = PaymentOrder(
            listing_id=listing.id,
            purchase_type="listing_promotion",
            user_id=user_id,
            fee_plan_id=None,
            contact_access_fee_plan_id=None,
            promotion_plan_id=plan.id,
            promotion_duration_days=plan.duration_days,
            plan_version=plan.version,
            amount=plan.amount,
            currency=plan.currency,
            validity_days=None,
            access_duration_days=None,
            status="awaiting_payment",
            expires_at=now + timedelta(hours=payment_config.payment_window_hours),
        )
        db.add(order)
        db.commit()
        db.refresh(order)
        return order

    except (
        ListingNotFoundError,
        PromotionListingOwnershipError,
        PromotionListingNotEligibleError,
        ActiveListingPromotionExistsError,
        PromotionPaymentOrderConflictError,
        PromotionPlanNotFoundError,
        PromotionPlanInactiveError,
        PromotionTypeNotFoundError,
        InactivePromotionTypeError,
        PaymentConfigNotFoundError,
    ):
        db.rollback()
        raise

    except Exception:
        db.rollback()
        raise


def create_promotion_type(
    db: Session,
    *,
    code: str,
    display_name: str,
    description: str | None,
    display_order: int,
    admin_id: UUID,
) -> PromotionType:
    try:
        promotion_type = PromotionType(
            code=code,
            display_name=display_name,
            description=description,
            display_order=display_order,
            is_active=True,
            created_by=admin_id,
        )
        db.add(promotion_type)
        db.commit()
        db.refresh(promotion_type)
        return promotion_type
    except IntegrityError as exc:
        db.rollback()
        raise PromotionTypeConflictError from exc
    except Exception:
        db.rollback()
        raise


def list_promotion_types(
    db: Session,
    *,
    is_active: bool | None = None,
) -> list[PromotionType]:
    statement = select(PromotionType)
    if is_active is not None:
        statement = statement.where(PromotionType.is_active.is_(is_active))
    return list(
        db.scalars(
            statement.order_by(
                PromotionType.display_order,
                PromotionType.created_at,
            )
        ).all()
    )


def update_promotion_type_status(
    db: Session,
    *,
    promotion_type_id: UUID,
    is_active: bool,
) -> PromotionType:
    promotion_type = db.scalar(
        select(PromotionType)
        .where(PromotionType.id == promotion_type_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if promotion_type is None:
        raise PromotionTypeNotFoundError

    if promotion_type.is_active != is_active:
        promotion_type.is_active = is_active
        db.commit()
        db.refresh(promotion_type)

    return promotion_type


def create_promotion_plan(
    db: Session,
    *,
    promotion_type_id: UUID,
    duration_days: int,
    amount: Decimal,
    admin_id: UUID,
) -> PromotionPlan:
    try:
        promotion_type = db.scalar(
            select(PromotionType)
            .where(PromotionType.id == promotion_type_id)
            .with_for_update()
        )
        if promotion_type is None:
            raise PromotionTypeNotFoundError
        if not promotion_type.is_active:
            raise InactivePromotionTypeError

        latest_version = db.scalar(
            select(func.max(PromotionPlan.version)).where(
                PromotionPlan.promotion_type_id == promotion_type_id
            )
        )

        active_plan = db.scalar(
            select(PromotionPlan)
            .where(
                PromotionPlan.promotion_type_id == promotion_type_id,
                PromotionPlan.duration_days == duration_days,
                PromotionPlan.is_active.is_(True),
            )
            .with_for_update()
        )
        if active_plan is not None:
            active_plan.is_active = False
            db.flush()

        plan = PromotionPlan(
            promotion_type_id=promotion_type_id,
            version=(latest_version or 0) + 1,
            duration_days=duration_days,
            amount=amount,
            currency="ETB",
            is_active=True,
            created_by=admin_id,
        )
        db.add(plan)
        db.commit()
        db.refresh(plan)
        return plan

    except (PromotionTypeNotFoundError, InactivePromotionTypeError):
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise PromotionPlanConflictError from exc
    except Exception:
        db.rollback()
        raise


def list_promotion_plans(
    db: Session,
    *,
    promotion_type_id: UUID | None = None,
    is_active: bool | None = None,
) -> list[PromotionPlan]:
    statement = select(PromotionPlan)
    if promotion_type_id is not None:
        statement = statement.where(
            PromotionPlan.promotion_type_id == promotion_type_id
        )
    if is_active is not None:
        statement = statement.where(PromotionPlan.is_active.is_(is_active))
    return list(
        db.scalars(
            statement.order_by(
                PromotionPlan.promotion_type_id,
                PromotionPlan.version.desc(),
            )
        ).all()
    )


def update_promotion_plan_status(
    db: Session,
    *,
    plan_id: UUID,
    is_active: bool,
) -> PromotionPlan:
    try:
        plan = db.scalar(
            select(PromotionPlan)
            .where(PromotionPlan.id == plan_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if plan is None:
            raise PromotionPlanNotFoundError

        if plan.is_active == is_active:
            return plan

        if is_active:
            promotion_type = db.scalar(
                select(PromotionType)
                .where(PromotionType.id == plan.promotion_type_id)
                .with_for_update()
            )
            if promotion_type is None:
                raise PromotionTypeNotFoundError
            if not promotion_type.is_active:
                raise InactivePromotionTypeError

            active_plan = db.scalar(
                select(PromotionPlan)
                .where(
                    PromotionPlan.promotion_type_id == plan.promotion_type_id,
                    PromotionPlan.duration_days == plan.duration_days,
                    PromotionPlan.is_active.is_(True),
                    PromotionPlan.id != plan.id,
                )
                .with_for_update()
            )
            if active_plan is not None:
                active_plan.is_active = False
                db.flush()

        plan.is_active = is_active
        db.commit()
        db.refresh(plan)
        return plan

    except (
        PromotionPlanNotFoundError,
        PromotionTypeNotFoundError,
        InactivePromotionTypeError,
    ):
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise PromotionPlanConflictError from exc
    except Exception:
        db.rollback()
        raise


def get_listing_contact(
    db: Session,
    *,
    listing_id: UUID,
    user_id: UUID,
) -> User:
    listing = db.get(Listing, listing_id)
    if listing is None:
        raise ListingNotFoundError

    now = datetime.now(UTC)
    entitlement = db.scalar(
        select(ContactAccess)
        .where(
            ContactAccess.user_id == user_id,
            ContactAccess.listing_id == listing_id,
            ContactAccess.expires_at > now,
        )
        .order_by(ContactAccess.expires_at.desc())
    )
    if entitlement is None:
        raise ContactAccessUnavailableError

    owner = db.get(User, listing.owner_id)
    if owner is None:
        raise ListingNotFoundError

    return owner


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

        now = datetime.now(UTC)

        if order.purchase_type == "listing_publication":
            if listing.lifecycle_status != "approved_unpaid":
                raise ListingNotEligibleError

        elif order.purchase_type == "listing_contact_access":
            if not _is_contact_access_listing_eligible(listing, now):
                raise ContactAccessListingNotEligibleError

        elif order.purchase_type == "listing_promotion":
            listing_expires_at = listing.expires_at
            if listing_expires_at is not None and listing_expires_at.tzinfo is None:
                listing_expires_at = listing_expires_at.replace(tzinfo=UTC)

            hold_expires_at = listing.hold_expires_at
            if hold_expires_at is not None and hold_expires_at.tzinfo is None:
                hold_expires_at = hold_expires_at.replace(tzinfo=UTC)

            if (
                listing.lifecycle_status != "published"
                or listing.availability_status != "available"
                or listing_expires_at is None
                or listing_expires_at <= now
                or (hold_expires_at is not None and hold_expires_at > now)
            ):
                raise PromotionListingNotEligibleError

            if (
                order.promotion_plan_id is None
                or order.promotion_duration_days is None
                or order.promotion_duration_days <= 0
                or order.plan_version is None
            ):
                raise ValueError("Promotion order is missing its plan snapshot.")

            promotion_plan = db.scalar(
                select(PromotionPlan)
                .where(PromotionPlan.id == order.promotion_plan_id)
                .with_for_update()
            )

            if promotion_plan is None:
                raise ValueError("Promotion plan does not exist.")

            existing_promotion = db.scalar(
                select(ListingPromotion).where(
                    ListingPromotion.payment_order_id == order.id
                )
            )

            if existing_promotion is not None:
                raise ValueError("This payment order already activated a promotion.")

            active_promotions = db.scalars(
                select(ListingPromotion)
                .where(
                    ListingPromotion.listing_id == listing.id,
                    ListingPromotion.status == "active",
                )
                .with_for_update()
            ).all()

            for promotion in active_promotions:
                promotion_expires_at = promotion.expires_at
                if promotion_expires_at.tzinfo is None:
                    promotion_expires_at = promotion_expires_at.replace(tzinfo=UTC)

                if promotion_expires_at <= now:
                    promotion.status = "expired"

            db.flush()

            active_promotion = db.scalar(
                select(ListingPromotion)
                .where(
                    ListingPromotion.listing_id == listing.id,
                    ListingPromotion.status == "active",
                )
                .with_for_update()
            )

            if active_promotion is not None:
                active_expires_at = active_promotion.expires_at
                if active_expires_at.tzinfo is None:
                    active_expires_at = active_expires_at.replace(tzinfo=UTC)

                if active_expires_at > now:
                    raise ActiveListingPromotionExistsError

        else:
            raise ValueError("Unsupported payment purchase type.")

        attempt.status = "confirmed"
        attempt.verified_amount = verified_amount
        attempt.verified_by = admin_id
        attempt.verified_at = now
        attempt.rejection_reason = None

        order.status = "paid"

        if order.purchase_type == "listing_publication":
            if order.validity_days is None:
                raise ValueError("Listing publication order is missing its duration.")

            listing.lifecycle_status = "published"
            listing.expires_at = now + timedelta(days=order.validity_days)

        elif order.purchase_type == "listing_contact_access":
            if order.access_duration_days is None:
                raise ValueError("Contact-access order is missing its duration.")

            db.add(
                ContactAccess(
                    user_id=order.user_id,
                    listing_id=listing.id,
                    payment_order_id=order.id,
                    granted_at=now,
                    expires_at=now + timedelta(days=order.access_duration_days),
                )
            )

        elif order.purchase_type == "listing_promotion":
            db.add(
                ListingPromotion(
                    listing_id=listing.id,
                    payment_order_id=order.id,
                    promotion_type_id=promotion_plan.promotion_type_id,
                    promotion_plan_id=promotion_plan.id,
                    plan_version=order.plan_version,
                    duration_days=order.promotion_duration_days,
                    started_at=now,
                    expires_at=now + timedelta(days=order.promotion_duration_days),
                    status="active",
                )
            )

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
        ContactAccessListingNotEligibleError,
        PromotionListingNotEligibleError,
        ActiveListingPromotionExistsError,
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


def get_payment_reconciliation(
    db: Session,
    *,
    payment_method_id: UUID | None = None,
    status: str | None = None,
    created_from: datetime | None = None,
    created_before: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> PaymentReconciliationResponse:
    if status is not None and status not in {"pending", "confirmed", "rejected"}:
        raise ValueError("Invalid payment attempt status.")

    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100.")

    if offset < 0:
        raise ValueError("offset must be non-negative.")

    if created_from is not None and created_from.utcoffset() is None:
        raise ValueError("created_from must include a timezone.")

    if created_before is not None and created_before.utcoffset() is None:
        raise ValueError("created_before must include a timezone.")

    if (
        created_from is not None
        and created_before is not None
        and created_from > created_before
    ):
        raise ValueError("created_from must be before or equal to created_before.")

    filters = []

    if payment_method_id is not None:
        filters.append(PaymentAttempt.payment_method_id == payment_method_id)

    if status is not None:
        filters.append(PaymentAttempt.status == status)

    if created_from is not None:
        filters.append(PaymentAttempt.created_at >= created_from)

    if created_before is not None:
        filters.append(PaymentAttempt.created_at < created_before)

    aggregate_rows = db.execute(
        select(
            PaymentAttempt.currency,
            func.sum(case((PaymentAttempt.status == "pending", 1), else_=0)).label(
                "pending_count"
            ),
            func.sum(case((PaymentAttempt.status == "confirmed", 1), else_=0)).label(
                "confirmed_count"
            ),
            func.sum(case((PaymentAttempt.status == "rejected", 1), else_=0)).label(
                "rejected_count"
            ),
            func.sum(PaymentAttempt.claimed_amount).label("claimed_amount"),
            func.coalesce(
                func.sum(PaymentDecisionAudit.verified_amount),
                Decimal("0.00"),
            ).label("verified_amount"),
        )
        .select_from(PaymentAttempt)
        .join(PaymentOrder, PaymentOrder.id == PaymentAttempt.payment_order_id)
        .join(PaymentMethod, PaymentMethod.id == PaymentAttempt.payment_method_id)
        .outerjoin(
            PaymentDecisionAudit,
            PaymentDecisionAudit.payment_attempt_id == PaymentAttempt.id,
        )
        .where(*filters)
        .group_by(PaymentAttempt.currency)
        .order_by(PaymentAttempt.currency)
    ).all()

    status_counts = {
        "pending": 0,
        "confirmed": 0,
        "rejected": 0,
    }
    currency_totals = []

    for row in aggregate_rows:
        status_counts["pending"] += row.pending_count
        status_counts["confirmed"] += row.confirmed_count
        status_counts["rejected"] += row.rejected_count
        currency_totals.append(
            PaymentReconciliationCurrencyTotals(
                currency=row.currency,
                claimed_amount=row.claimed_amount,
                verified_amount=row.verified_amount,
            )
        )

    result_rows = db.execute(
        select(PaymentAttempt, PaymentOrder, PaymentMethod, PaymentDecisionAudit)
        .join(PaymentOrder, PaymentOrder.id == PaymentAttempt.payment_order_id)
        .join(PaymentMethod, PaymentMethod.id == PaymentAttempt.payment_method_id)
        .outerjoin(
            PaymentDecisionAudit,
            PaymentDecisionAudit.payment_attempt_id == PaymentAttempt.id,
        )
        .where(*filters)
        .order_by(PaymentAttempt.created_at.desc(), PaymentAttempt.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    items = []

    for attempt, order, method, audit in result_rows:
        verification = (
            PaymentReconciliationVerificationResponse(
                decision=audit.decision,
                admin_id=audit.admin_id,
                attempt_status_before=audit.attempt_status_before,
                attempt_status_after=audit.attempt_status_after,
                order_status_before=audit.order_status_before,
                order_status_after=audit.order_status_after,
                verified_amount=audit.verified_amount,
                amount_mismatch_override=audit.amount_mismatch_override,
                reason=audit.reason,
                decided_at=audit.created_at,
            )
            if audit is not None
            else None
        )
        items.append(
            PaymentReconciliationRecordResponse(
                attempt=PaymentReconciliationAttemptResponse(
                    id=attempt.id,
                    payment_order_id=attempt.payment_order_id,
                    payment_method_id=attempt.payment_method_id,
                    status=attempt.status,
                    transaction_reference=attempt.transaction_reference,
                    claimed_amount=attempt.claimed_amount,
                    currency=attempt.currency,
                    payer_name=attempt.payer_name,
                    payer_phone=attempt.payer_phone,
                    created_at=attempt.created_at,
                ),
                order=PaymentReconciliationOrderResponse(
                    id=order.id,
                    listing_id=order.listing_id,
                    purchase_type=order.purchase_type,
                    user_id=order.user_id,
                    status=order.status,
                    amount=order.amount,
                    currency=order.currency,
                    expires_at=order.expires_at,
                    created_at=order.created_at,
                ),
                payment_method=PaymentReconciliationMethodResponse(
                    id=method.id,
                    name=method.name,
                    code=method.code,
                ),
                verification=verification,
            )
        )

    return PaymentReconciliationResponse(
        items=items,
        pagination=PaymentReconciliationPagination(
            limit=limit,
            offset=offset,
            total=sum(status_counts.values()),
        ),
        summary=PaymentReconciliationSummary(
            counts_by_status=PaymentReconciliationStatusCounts(**status_counts),
            amounts_by_currency=currency_totals,
        ),
    )
