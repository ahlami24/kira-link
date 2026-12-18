import logging
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.modules.catalogue.models import PropertyCategory, PropertyType
from app.modules.listings.models import Listing, ListingPhoto, ListingReview
from app.modules.listings.photo_validation import get_photo_media_type
from app.modules.listings.schemas import (
    AdminListingResponse,
    ListingCreate,
    ListingLocale,
    ListingResponse,
    ListingUpdate,
    PublicListingResponse,
)
from app.modules.locations.models import Area, Neighborhood, Town
from app.modules.users.models import User
from app.shared.storage.base import StorageBackend

logger = logging.getLogger(__name__)


class InvalidPropertyTypeError(Exception):
    pass


class InvalidAreaError(Exception):
    pass


class InvalidSeatingCapacityError(Exception):
    pass


class MissingTranslationError(Exception):
    pass


class ListingPhotoNotFoundError(Exception):
    pass


class ListingPhotoStateConflictError(Exception):
    pass


class ListingPhotoLimitExceededError(Exception):
    pass


class InvalidListingPhotoOrderError(Exception):
    pass


class ListingSubmissionStateConflictError(Exception):
    pass


class InsufficientListingPhotosError(Exception):
    pass


class ListingNotFoundError(Exception):
    pass


class ListingReviewStateConflictError(Exception):
    pass


class ListingUpdateStateConflictError(Exception):
    pass


class InvalidListingReviewReasonError(Exception):
    pass


def upload_listing_photo(
    db: Session,
    listing_id: UUID,
    owner_id: UUID,
    content: bytes,
    storage: StorageBackend,
) -> ListingPhoto:
    storage_key: str | None = None
    storage_save_attempted = False

    try:
        listing = db.scalar(
            select(Listing)
            .where(
                Listing.id == listing_id,
                Listing.owner_id == owner_id,
            )
            .with_for_update()
        )

        if listing is None:
            raise ListingPhotoNotFoundError

        if listing.lifecycle_status not in {"draft", "rejected"}:
            raise ListingPhotoStateConflictError(
                "Photos cannot be uploaded for this listing status."
            )

        photo_count = db.scalar(
            select(func.count())
            .select_from(ListingPhoto)
            .where(ListingPhoto.listing_id == listing.id)
        )
        photo_count = photo_count or 0

        if photo_count >= settings.MAX_PHOTOS_PER_LISTING:
            raise ListingPhotoLimitExceededError(
                "Maximum number of photos for this listing has been reached."
            )

        storage_key = f"listings/{listing.id}/{uuid4()}"
        storage_save_attempted = True
        storage.save(storage_key, content)

        photo = ListingPhoto(
            listing_id=listing.id,
            storage_key=storage_key,
            position=photo_count,
        )
        db.add(photo)
        db.flush()
        db.refresh(photo)
        db.commit()

        return photo
    except Exception:
        try:
            db.rollback()
        except Exception:
            logger.exception("Failed to roll back photo upload transaction.")

        if storage_save_attempted and storage_key is not None:
            try:
                storage.delete(storage_key)
            except Exception:
                logger.exception(
                    "Failed to clean up uploaded photo %s after storage or "
                    "database failure.",
                    storage_key,
                )

        raise


def reorder_listing_photos(
    db: Session,
    listing_id: UUID,
    owner_id: UUID,
    photo_ids: list[UUID],
) -> list[ListingPhoto]:
    try:
        listing = db.scalar(
            select(Listing)
            .where(
                Listing.id == listing_id,
                Listing.owner_id == owner_id,
            )
            .with_for_update()
        )

        if listing is None:
            raise ListingPhotoNotFoundError

        if listing.lifecycle_status not in {"draft", "rejected"}:
            raise ListingPhotoStateConflictError(
                "Photos cannot be reordered for this listing status."
            )

        photos = db.scalars(
            select(ListingPhoto).where(ListingPhoto.listing_id == listing.id)
        ).all()
        existing_photo_ids = {photo.id for photo in photos}

        if len(set(photo_ids)) != len(photo_ids):
            raise InvalidListingPhotoOrderError(
                "Photo order must not contain duplicate IDs."
            )

        if set(photo_ids) != existing_photo_ids:
            raise InvalidListingPhotoOrderError(
                "Photo order must include every photo belonging to the listing."
            )

        photos_by_id = {photo.id: photo for photo in photos}
        max_position = max((photo.position for photo in photos), default=-1)
        reordered_photos = [photos_by_id[photo_id] for photo_id in photo_ids]

        for offset, photo in enumerate(reordered_photos, start=1):
            photo.position = max_position + offset
        db.flush()

        for position, photo in enumerate(reordered_photos):
            photo.position = position
        db.flush()
        db.commit()
    except Exception:
        try:
            db.rollback()
        except Exception:
            logger.exception("Failed to roll back photo reordering transaction.")
        raise

    return reordered_photos


def replace_listing_photo(
    db: Session,
    listing_id: UUID,
    owner_id: UUID,
    photo_id: UUID,
    content: bytes,
    storage: StorageBackend,
) -> ListingPhoto:
    storage_key: str | None = None
    storage_save_attempted = False

    try:
        listing = db.scalar(
            select(Listing)
            .where(
                Listing.id == listing_id,
                Listing.owner_id == owner_id,
            )
            .with_for_update()
        )

        if listing is None:
            raise ListingPhotoNotFoundError

        if listing.lifecycle_status not in {"draft", "rejected"}:
            raise ListingPhotoStateConflictError(
                "Photos cannot be replaced for this listing status."
            )

        photo = db.scalar(
            select(ListingPhoto).where(
                ListingPhoto.id == photo_id,
                ListingPhoto.listing_id == listing.id,
            )
        )

        if photo is None:
            raise ListingPhotoNotFoundError

        old_storage_key = photo.storage_key
        storage_key = f"listings/{listing.id}/{uuid4()}"
        storage_save_attempted = True
        storage.save(storage_key, content)

        photo.storage_key = storage_key
        db.flush()
        db.commit()
    except Exception:
        try:
            db.rollback()
        except Exception:
            logger.exception("Failed to roll back photo replacement transaction.")

        if storage_save_attempted and storage_key is not None:
            try:
                storage.delete(storage_key)
            except Exception:
                logger.exception(
                    "Failed to clean up replacement photo %s after storage or "
                    "database failure.",
                    storage_key,
                )

        raise

    try:
        storage.delete(old_storage_key)
    except Exception:
        logger.exception(
            "Failed to delete old stored photo %s after photo replacement.",
            old_storage_key,
        )

    return photo


def delete_listing_photo(
    db: Session,
    listing_id: UUID,
    photo_id: UUID,
    owner_id: UUID,
    storage: StorageBackend,
) -> None:
    try:
        listing = db.scalar(
            select(Listing)
            .where(
                Listing.id == listing_id,
                Listing.owner_id == owner_id,
            )
            .with_for_update()
        )

        if listing is None:
            raise ListingPhotoNotFoundError

        if listing.lifecycle_status not in {"draft", "rejected"}:
            raise ListingPhotoStateConflictError(
                "Photos cannot be deleted for this listing status."
            )

        photo = db.scalar(
            select(ListingPhoto).where(
                ListingPhoto.id == photo_id,
                ListingPhoto.listing_id == listing.id,
            )
        )

        if photo is None:
            raise ListingPhotoNotFoundError

        storage_key = photo.storage_key
        listing_photos = db.scalars(
            select(ListingPhoto)
            .where(ListingPhoto.listing_id == listing.id)
            .order_by(ListingPhoto.position, ListingPhoto.id)
        ).all()
        max_position = max(item.position for item in listing_photos)
        remaining_photos = [item for item in listing_photos if item.id != photo.id]

        db.delete(photo)
        db.flush()

        for offset, remaining_photo in enumerate(remaining_photos, start=1):
            remaining_photo.position = max_position + offset
        db.flush()

        for position, remaining_photo in enumerate(remaining_photos):
            remaining_photo.position = position
        db.flush()
        db.commit()
    except Exception:
        try:
            db.rollback()
        except Exception:
            logger.exception("Failed to roll back photo deletion transaction.")
        raise

    try:
        storage.delete(storage_key)
    except Exception:
        logger.exception(
            "Failed to delete stored photo %s after database deletion.",
            storage_key,
        )


def get_listing_photo(
    db: Session,
    listing_id: UUID,
    photo_id: UUID,
    current_user_id: UUID | None,
    storage: StorageBackend,
    current_user_is_admin: bool = False,
) -> tuple[bytes, str]:
    listing = db.scalar(select(Listing).where(Listing.id == listing_id))

    if listing is None:
        raise ListingPhotoNotFoundError

    photo = db.scalar(
        select(ListingPhoto).where(
            ListingPhoto.id == photo_id,
            ListingPhoto.listing_id == listing.id,
        )
    )

    if photo is None:
        raise ListingPhotoNotFoundError

    now = datetime.now(UTC)
    is_public = (
        db.execute(
            _public_listing_statement().where(
                Listing.id == listing.id,
                _public_listing_visibility_condition(now),
            )
        ).first()
        is not None
    )

    is_admin_pending_review = (
        current_user_id is not None
        and current_user_is_admin
        and listing.lifecycle_status == "pending_review"
    )
    if (
        not is_public
        and current_user_id != listing.owner_id
        and not is_admin_pending_review
    ):
        raise ListingPhotoNotFoundError

    try:
        content = storage.read(photo.storage_key)
    except FileNotFoundError:
        raise ListingPhotoNotFoundError from None

    return content, get_photo_media_type(content)


def resolve_translation(
    translations: list,
    requested_locale: ListingLocale,
) -> str:
    priority = list(dict.fromkeys([requested_locale, "om", "en", "am"]))

    for locale in priority:
        for translation in translations:
            if translation.locale == locale:
                return translation.label

    raise MissingTranslationError(
        f"No translation available for locale '{requested_locale}'."
    )


def create_listing(
    db: Session,
    owner_id: UUID,
    listing_data: ListingCreate,
) -> Listing:
    property_type = _get_active_property_type(db, listing_data.property_type_id)
    area = _get_active_area(db, listing_data.area_id)

    if (
        property_type.category.slug != "halls"
        and listing_data.seating_capacity is not None
    ):
        raise InvalidSeatingCapacityError("Seating capacity is only allowed for halls.")

    listing = Listing(
        owner_id=owner_id,
        property_type_id=property_type.id,
        area_id=area.id,
        monthly_rent=listing_data.monthly_rent,
        size_sqm=listing_data.size_sqm,
        seating_capacity=listing_data.seating_capacity,
        description=listing_data.description,
        location_detail=listing_data.location_detail,
        lifecycle_status="draft",
        availability_status="available",
    )

    db.add(listing)
    db.commit()
    db.refresh(listing)

    return listing


def _get_active_property_type(
    db: Session,
    property_type_id: UUID,
) -> PropertyType:
    property_type = db.scalar(
        select(PropertyType)
        .join(PropertyCategory)
        .where(
            PropertyType.id == property_type_id,
            PropertyType.is_active.is_(True),
            PropertyCategory.is_active.is_(True),
        )
    )

    if property_type is None:
        raise InvalidPropertyTypeError("Property type not found or inactive.")

    return property_type


def _get_active_area(db: Session, area_id: UUID) -> Area:
    area = db.scalar(
        select(Area)
        .join(Neighborhood)
        .join(Town)
        .where(
            Area.id == area_id,
            Area.is_active.is_(True),
            Neighborhood.is_active.is_(True),
            Town.is_active.is_(True),
        )
    )

    if area is None:
        raise InvalidAreaError("Area, neighborhood, or town not found or inactive.")

    return area


def update_listing(
    db: Session,
    listing_id: UUID,
    owner_id: UUID,
    listing_data: ListingUpdate,
) -> Listing:
    try:
        listing = db.scalar(
            select(Listing)
            .where(
                Listing.id == listing_id,
                Listing.owner_id == owner_id,
            )
            .with_for_update()
        )
        if listing is None:
            raise ListingNotFoundError

        if listing.lifecycle_status not in {"draft", "rejected"}:
            raise ListingUpdateStateConflictError(
                "Only draft or rejected listings can be updated."
            )

        updates = listing_data.model_dump(exclude_unset=True)
        effective_property_type_id = updates.get(
            "property_type_id",
            listing.property_type_id,
        )
        if "property_type_id" in updates or "seating_capacity" in updates:
            property_type = _get_active_property_type(
                db,
                effective_property_type_id,
            )
            effective_seating_capacity = updates.get(
                "seating_capacity",
                listing.seating_capacity,
            )
            if (
                effective_seating_capacity is not None
                and property_type.category.slug != "halls"
            ):
                raise InvalidSeatingCapacityError(
                    "Seating capacity is only allowed for halls."
                )

        if "area_id" in updates:
            _get_active_area(db, updates["area_id"])

        for field, value in updates.items():
            setattr(listing, field, value)

        latest_review = None
        if listing.lifecycle_status == "rejected":
            latest_review = db.scalar(
                select(ListingReview)
                .where(ListingReview.listing_id == listing.id)
                .order_by(
                    ListingReview.created_at.desc(),
                    ListingReview.id.desc(),
                )
                .limit(1)
            )

        db.commit()
        db.refresh(listing)
        listing.latest_review_decision = (
            latest_review.decision if latest_review is not None else None
        )
        listing.rejection_reason = (
            latest_review.reason if latest_review is not None else None
        )
    except Exception:
        try:
            db.rollback()
        except Exception:
            logger.exception("Failed to roll back listing update transaction.")
        raise

    return listing


def submit_listing_for_review(
    db: Session,
    listing_id: UUID,
    owner_id: UUID,
) -> Listing:
    try:
        listing = db.scalar(
            select(Listing)
            .where(
                Listing.id == listing_id,
                Listing.owner_id == owner_id,
            )
            .with_for_update()
        )

        if listing is None:
            raise ListingPhotoNotFoundError

        if listing.lifecycle_status not in {"draft", "rejected"}:
            raise ListingSubmissionStateConflictError(
                "Only draft or rejected listings can be submitted for review."
            )

        latest_review = None
        if listing.lifecycle_status == "rejected":
            latest_review = db.scalar(
                select(ListingReview)
                .where(ListingReview.listing_id == listing.id)
                .order_by(
                    ListingReview.created_at.desc(),
                    ListingReview.id.desc(),
                )
                .limit(1)
            )

        photo_count = db.scalar(
            select(func.count())
            .select_from(ListingPhoto)
            .where(ListingPhoto.listing_id == listing.id)
        )
        photo_count = photo_count or 0

        if photo_count < settings.MIN_PHOTOS_PER_LISTING:
            raise InsufficientListingPhotosError(
                "At least "
                f"{settings.MIN_PHOTOS_PER_LISTING} photos are required "
                "before submitting this listing."
            )

        listing.lifecycle_status = "pending_review"
        db.commit()
        db.refresh(listing)
        listing.latest_review_decision = (
            latest_review.decision if latest_review is not None else None
        )
        listing.rejection_reason = (
            latest_review.reason if latest_review is not None else None
        )
    except Exception:
        try:
            db.rollback()
        except Exception:
            logger.exception("Failed to roll back listing submission transaction.")
        raise

    return listing


def _record_listing_review(
    db: Session,
    listing_id: UUID,
    admin_id: UUID,
    decision: Literal["approved", "rejected"],
    reason: str | None,
) -> Listing:
    try:
        listing = db.scalar(
            select(Listing).where(Listing.id == listing_id).with_for_update()
        )

        if listing is None:
            raise ListingNotFoundError

        if listing.lifecycle_status != "pending_review":
            raise ListingReviewStateConflictError(
                "Only listings pending review can be approved or rejected."
            )

        if decision == "rejected":
            reason = reason.strip() if reason is not None else ""
            if not reason or len(reason) > 1000:
                raise InvalidListingReviewReasonError(
                    "A rejection reason between 1 and 1000 characters is required."
                )
            next_status = "rejected"
        else:
            reason = None
            next_status = "approved_unpaid"

        listing.lifecycle_status = next_status
        db.add(
            ListingReview(
                listing_id=listing.id,
                admin_id=admin_id,
                decision=decision,
                reason=reason,
            )
        )
        db.flush()
        db.commit()
        db.refresh(listing)
        listing.latest_review_decision = decision
        listing.rejection_reason = reason
    except Exception:
        try:
            db.rollback()
        except Exception:
            logger.exception("Failed to roll back listing review transaction.")
        raise

    return listing


def approve_listing(
    db: Session,
    listing_id: UUID,
    admin_id: UUID,
) -> Listing:
    return _record_listing_review(
        db,
        listing_id,
        admin_id,
        decision="approved",
        reason=None,
    )


def reject_listing(
    db: Session,
    listing_id: UUID,
    admin_id: UUID,
    reason: str,
) -> Listing:
    return _record_listing_review(
        db,
        listing_id,
        admin_id,
        decision="rejected",
        reason=reason,
    )


def _public_listing_statement():
    return (
        select(
            Listing,
            PropertyType,
            PropertyCategory,
            Area,
            Neighborhood,
            Town,
        )
        .join(PropertyType, Listing.property_type_id == PropertyType.id)
        .join(PropertyCategory, PropertyType.category_id == PropertyCategory.id)
        .join(Area, Listing.area_id == Area.id)
        .join(Neighborhood, Area.neighborhood_id == Neighborhood.id)
        .join(Town, Neighborhood.town_id == Town.id)
        .join(User, Listing.owner_id == User.id)
        .options(
            selectinload(PropertyType.translations),
            selectinload(PropertyCategory.translations),
            selectinload(Area.translations),
            selectinload(Neighborhood.translations),
            selectinload(Town.translations),
        )
        .where(
            User.is_active.is_(True),
            PropertyCategory.is_active.is_(True),
            PropertyType.is_active.is_(True),
            Town.is_active.is_(True),
            Neighborhood.is_active.is_(True),
            Area.is_active.is_(True),
        )
    )


def _get_public_listing_photos(
    db: Session,
    listing_ids: list[UUID],
) -> dict[UUID, list[ListingPhoto]]:
    if not listing_ids:
        return {}

    photos_by_listing_id: dict[UUID, list[ListingPhoto]] = {
        listing_id: [] for listing_id in listing_ids
    }
    photos = db.scalars(
        select(ListingPhoto)
        .where(ListingPhoto.listing_id.in_(listing_ids))
        .order_by(ListingPhoto.listing_id, ListingPhoto.position)
    ).all()

    for photo in photos:
        photos_by_listing_id[photo.listing_id].append(photo)

    return photos_by_listing_id


def _build_public_listing(
    row,
    locale: ListingLocale,
    photos: list[ListingPhoto],
) -> PublicListingResponse:
    (
        listing,
        property_type,
        category,
        area,
        neighborhood,
        town,
    ) = row

    return PublicListingResponse(
        id=listing.id,
        monthly_rent=listing.monthly_rent,
        size_sqm=listing.size_sqm,
        seating_capacity=listing.seating_capacity,
        description=listing.description,
        location_detail=listing.location_detail,
        category={
            "id": category.id,
            "slug": category.slug,
            "label": resolve_translation(category.translations, locale),
        },
        property_type={
            "id": property_type.id,
            "slug": property_type.slug,
            "label": resolve_translation(property_type.translations, locale),
        },
        location={
            "town": {
                "id": town.id,
                "slug": town.slug,
                "label": resolve_translation(town.translations, locale),
            },
            "neighborhood": {
                "id": neighborhood.id,
                "slug": neighborhood.slug,
                "label": resolve_translation(neighborhood.translations, locale),
            },
            "area": {
                "id": area.id,
                "slug": area.slug,
                "label": resolve_translation(area.translations, locale),
            },
        },
        photos=[
            {
                "id": photo.id,
                "position": photo.position,
                "url": f"/listings/{listing.id}/photos/{photo.id}/file",
            }
            for photo in photos
        ],
        created_at=listing.created_at,
    )


def _public_available_listing_condition(now: datetime):
    return and_(
        Listing.lifecycle_status == "published",
        Listing.availability_status == "available",
        or_(Listing.expires_at.is_(None), Listing.expires_at > now),
        or_(Listing.hold_expires_at.is_(None), Listing.hold_expires_at <= now),
    )


def _recently_rented_listing_condition(now: datetime):
    cutoff = now - timedelta(days=settings.RECENTLY_RENTED_DISPLAY_DAYS)
    return and_(
        Listing.lifecycle_status == "published",
        Listing.availability_status == "rented",
        Listing.rented_at.is_not(None),
        Listing.rented_at >= cutoff,
        Listing.rented_at <= now,
    )


def _public_listing_visibility_condition(now: datetime):
    return or_(
        _public_available_listing_condition(now),
        _recently_rented_listing_condition(now),
    )


def get_public_listings(
    db: Session,
    locale: ListingLocale,
) -> list[PublicListingResponse]:
    now = datetime.now(UTC)

    statement = (
        _public_listing_statement()
        .where(_public_available_listing_condition(now))
        .order_by(Listing.created_at.desc())
    )

    rows = db.execute(statement).all()
    photos_by_listing_id = _get_public_listing_photos(
        db,
        [row[0].id for row in rows],
    )

    return [
        _build_public_listing(
            row,
            locale,
            photos_by_listing_id[row[0].id],
        )
        for row in rows
    ]


def get_public_listing(
    db: Session,
    listing_id: UUID,
    locale: ListingLocale,
) -> PublicListingResponse | None:
    now = datetime.now(UTC)

    statement = _public_listing_statement().where(
        Listing.id == listing_id,
        _public_available_listing_condition(now),
    )

    row = db.execute(statement).first()

    if row is None:
        return None

    photos_by_listing_id = _get_public_listing_photos(db, [row[0].id])

    return _build_public_listing(
        row,
        locale,
        photos_by_listing_id[row[0].id],
    )


def get_recently_rented_listings(
    db: Session,
    locale: ListingLocale,
) -> list[PublicListingResponse]:
    now = datetime.now(UTC)

    statement = (
        _public_listing_statement()
        .where(_recently_rented_listing_condition(now))
        .order_by(Listing.rented_at.desc())
    )

    rows = db.execute(statement).all()
    photos_by_listing_id = _get_public_listing_photos(
        db,
        [row[0].id for row in rows],
    )

    return [
        _build_public_listing(
            row,
            locale,
            photos_by_listing_id[row[0].id],
        )
        for row in rows
    ]


def _build_admin_listing(
    row,
    locale: ListingLocale,
    photos: list[ListingPhoto],
) -> AdminListingResponse:
    listing, owner, property_type, category, area, neighborhood, town = row
    public_listing = _build_public_listing(
        (listing, property_type, category, area, neighborhood, town),
        locale,
        photos,
    )

    return AdminListingResponse(
        **public_listing.model_dump(),
        property_type_id=listing.property_type_id,
        area_id=listing.area_id,
        lifecycle_status=listing.lifecycle_status,
        availability_status=listing.availability_status,
        updated_at=listing.updated_at,
        owner={
            "id": owner.id,
            "full_name": owner.full_name,
            "phone_number": owner.phone_number,
            "email": owner.email,
        },
    )


def get_pending_review_listings(
    db: Session,
    locale: ListingLocale,
) -> list[AdminListingResponse]:
    statement = (
        select(
            Listing,
            User,
            PropertyType,
            PropertyCategory,
            Area,
            Neighborhood,
            Town,
        )
        .join(User, Listing.owner_id == User.id)
        .join(PropertyType, Listing.property_type_id == PropertyType.id)
        .join(PropertyCategory, PropertyType.category_id == PropertyCategory.id)
        .join(Area, Listing.area_id == Area.id)
        .join(Neighborhood, Area.neighborhood_id == Neighborhood.id)
        .join(Town, Neighborhood.town_id == Town.id)
        .options(
            selectinload(PropertyType.translations),
            selectinload(PropertyCategory.translations),
            selectinload(Area.translations),
            selectinload(Neighborhood.translations),
            selectinload(Town.translations),
        )
        .where(Listing.lifecycle_status == "pending_review")
    )
    rows = db.execute(statement).all()
    photos_by_listing_id = _get_public_listing_photos(
        db,
        [row[0].id for row in rows],
    )

    return [
        _build_admin_listing(
            row,
            locale,
            photos_by_listing_id[row[0].id],
        )
        for row in rows
    ]


def get_owner_listings(
    db: Session,
    owner_id: UUID,
) -> list[ListingResponse]:
    latest_reviews = (
        select(
            ListingReview.listing_id.label("listing_id"),
            ListingReview.decision.label("decision"),
            ListingReview.reason.label("reason"),
            func.row_number()
            .over(
                partition_by=ListingReview.listing_id,
                order_by=(
                    ListingReview.created_at.desc(),
                    ListingReview.id.desc(),
                ),
            )
            .label("review_rank"),
        )
        .where(
            ListingReview.listing_id.in_(
                select(Listing.id).where(Listing.owner_id == owner_id)
            )
        )
        .subquery()
    )
    statement = (
        select(
            Listing,
            latest_reviews.c.decision,
            latest_reviews.c.reason,
        )
        .outerjoin(
            latest_reviews,
            and_(
                latest_reviews.c.listing_id == Listing.id,
                latest_reviews.c.review_rank == 1,
            ),
        )
        .where(Listing.owner_id == owner_id)
        .order_by(Listing.created_at.desc(), Listing.id.desc())
    )

    listings = []
    for listing, review_decision, rejection_reason in db.execute(statement).all():
        listing.latest_review_decision = review_decision
        listing.rejection_reason = rejection_reason
        listings.append(ListingResponse.model_validate(listing))

    return listings
