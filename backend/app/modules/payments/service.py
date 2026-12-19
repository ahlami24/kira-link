from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.catalogue.models import PropertyType
from app.modules.payments.models import ListingFeePlan


class PropertyTypeNotFoundError(Exception):
    pass


class InactivePropertyTypeError(Exception):
    pass


class ListingFeePlanConflictError(Exception):
    pass


class ListingFeePlanNotFoundError(Exception):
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
        # Lock and refresh the property type to serialize plan creation
        # and ensure its current active status is checked.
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

        # Lock and refresh the property type to serialize status changes
        # and ensure its current active status is checked.
        property_type = db.scalar(
            select(PropertyType)
            .where(PropertyType.id == plan.property_type_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        if property_type is None:
            raise PropertyTypeNotFoundError

        # Refresh the plan after acquiring the property-type lock.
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
