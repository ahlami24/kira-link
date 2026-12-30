import logging
import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID, uuid4

import phonenumbers
from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.modules.catalogue.models import (
    PropertyCategory,
    PropertyFieldDefinition,
    PropertyType,
    PropertyTypeField,
    PropertyTypeRentalPeriod,
)
from app.modules.listings.models import (
    Listing,
    ListingPhoto,
    ListingPhotoConfig,
    ListingPhotoConfigAudit,
    ListingReview,
    ListingRevision,
    ListingRevisionReview,
)
from app.modules.listings.photo_validation import get_photo_media_type
from app.modules.listings.schemas import (
    AdminListingResponse,
    AdminListingRevisionResponse,
    AvailabilityStatus,
    ListingCreate,
    ListingLocale,
    ListingResponse,
    ListingUpdate,
    PublicListingPromotion,
    PublicListingResponse,
)
from app.modules.locations.models import Area, Neighborhood, Town
from app.modules.payments.models import ListingFeePlan
from app.modules.promotions.models import ListingPromotion, PromotionType
from app.modules.users.models import User
from app.shared.storage.base import StorageBackend

logger = logging.getLogger(__name__)


class InvalidPropertyTypeError(Exception):
    pass


class InvalidRentalPeriodError(Exception):
    pass


class InvalidAreaError(Exception):
    pass


class InvalidSeatingCapacityError(Exception):
    pass


class InvalidDynamicFieldValuesError(Exception):
    pass


class MissingTranslationError(Exception):
    pass


class ListingPhotoNotFoundError(Exception):
    pass


class ListingPhotoStateConflictError(Exception):
    pass


class ListingPhotoLimitExceededError(Exception):
    pass


class ListingPhotoConfigNotFoundError(Exception):
    pass


class ListingPhotoConfigNoChangesError(Exception):
    pass


class ListingPhotoConfigMinimumError(Exception):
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


class ListingAvailabilityStateConflictError(Exception):
    pass


class InvalidListingReviewReasonError(Exception):
    pass


class ListingRevisionNotFoundError(Exception):
    pass


class ListingRevisionStateConflictError(Exception):
    pass


class ListingRevisionConflictError(Exception):
    pass


class InvalidListingRevisionReviewReasonError(Exception):
    pass


LISTING_REVISION_FIELDS = (
    "property_type_id",
    "area_id",
    "title",
    "description_locale",
    "rent_amount",
    "rent_period",
    "size_sqm",
    "seating_capacity",
    "description",
    "location_detail",
    "dynamic_fields",
)

LISTING_SNAPSHOT_SCHEMA_VERSION = 3


def _listing_snapshot(listing: Listing) -> dict[str, Any]:
    snapshot = {}
    for field in LISTING_REVISION_FIELDS:
        value = getattr(listing, field)
        if isinstance(value, UUID):
            value = str(value)
        elif value is not None and field in {"rent_amount", "size_sqm"}:
            value = str(value)
        snapshot[field] = value
    return snapshot


def _validate_contact_text(value: str | None) -> None:
    if not value:
        return

    matches = phonenumbers.PhoneNumberMatcher(
        value,
        "ET",
        leniency=phonenumbers.Leniency.VALID,
    )
    if next(iter(matches), None) is not None:
        raise InvalidDynamicFieldValuesError(
            "Phone-number-like contact details are not allowed in public listing text."
        )


def _validate_listing_text_fields(
    *,
    title: str,
    description: str,
    location_detail: str | None,
) -> None:
    for value in (title, description, location_detail):
        _validate_contact_text(value)


def _validate_dynamic_field_values(
    db: Session,
    property_type_id: UUID,
    values: dict[str, Any],
    *,
    require_all: bool = False,
) -> None:
    assignments = db.scalars(
        select(PropertyTypeField)
        .options(
            selectinload(PropertyTypeField.field).selectinload(
                PropertyFieldDefinition.options
            )
        )
        .where(
            PropertyTypeField.property_type_id == property_type_id,
            PropertyTypeField.is_active.is_(True),
        )
    ).all()

    active_assignments = {
        assignment.field.key: assignment
        for assignment in assignments
        if assignment.field.is_active
    }

    if not isinstance(values, dict):
        raise InvalidDynamicFieldValuesError("Dynamic field values must be an object.")

    unknown_keys = set(values) - set(active_assignments)
    if unknown_keys:
        unknown_fields = ", ".join(sorted(unknown_keys))
        raise InvalidDynamicFieldValuesError(
            f"Unknown, inactive, or unassigned fields: {unknown_fields}."
        )

    if require_all:
        missing_keys = {
            key
            for key, assignment in active_assignments.items()
            if assignment.is_required
            and (
                key not in values
                or values[key] is None
                or (isinstance(values[key], str) and not values[key].strip())
            )
        }
        if missing_keys:
            raise InvalidDynamicFieldValuesError(
                f"Required fields are missing or empty: "
                f"{', '.join(sorted(missing_keys))}."
            )

    for key, value in values.items():
        assignment = active_assignments[key]
        field = assignment.field

        if field.field_type == "text":
            valid = isinstance(value, str)
            if valid:
                _validate_contact_text(value)

        elif field.field_type == "number":
            valid = not isinstance(value, bool) and (
                isinstance(value, int)
                or (isinstance(value, float) and math.isfinite(value))
            )

        elif field.field_type == "boolean":
            expected_values = str(value).lower() if isinstance(value, bool) else None
            valid = expected_values is not None and any(
                option.value == expected_values and option.is_active
                for option in field.options
            )

        elif field.field_type == "select":
            valid = isinstance(value, str) and any(
                option.value == value and option.is_active for option in field.options
            )

        else:
            valid = False

        if not valid:
            raise InvalidDynamicFieldValuesError(
                f"Invalid value for dynamic field '{key}'."
            )


def _validate_listing_snapshot(
    db: Session,
    snapshot: dict,
    *,
    require_all_dynamic_fields: bool = False,
) -> ListingCreate:
    normalized_snapshot = snapshot.copy()
    if "rent_amount" not in normalized_snapshot:
        normalized_snapshot["rent_amount"] = normalized_snapshot.get("monthly_rent")
        normalized_snapshot["rent_period"] = "monthly"
    normalized_snapshot.pop("monthly_rent", None)
    if "title" not in normalized_snapshot:
        normalized_snapshot["title"] = (
            normalized_snapshot.get("description", "").strip()[:255]
            or "Untitled listing"
        )
    normalized_snapshot.setdefault("description_locale", "om")
    normalized_snapshot.setdefault("dynamic_fields", {})
    listing_data = ListingCreate(**normalized_snapshot)
    property_type = _get_active_property_type(db, listing_data.property_type_id)
    _validate_dynamic_field_values(
        db,
        listing_data.property_type_id,
        listing_data.dynamic_fields,
        require_all=require_all_dynamic_fields,
    )
    _validate_listing_text_fields(
        title=listing_data.title,
        description=listing_data.description,
        location_detail=listing_data.location_detail,
    )
    _validate_rental_period(
        db,
        listing_data.property_type_id,
        listing_data.rent_period,
    )
    _get_active_area(db, listing_data.area_id)

    if (
        property_type.category.slug != "halls"
        and listing_data.seating_capacity is not None
    ):
        raise InvalidSeatingCapacityError("Seating capacity is only allowed for halls.")

    return listing_data


def _next_listing_revision_number(db: Session, listing_id: UUID) -> int:
    latest_number = db.scalar(
        select(func.max(ListingRevision.revision_number)).where(
            ListingRevision.listing_id == listing_id
        )
    )
    return (latest_number or 0) + 1


def _get_owned_listing(
    db: Session,
    listing_id: UUID,
    owner_id: UUID,
) -> Listing:
    listing = db.scalar(
        select(Listing).where(Listing.id == listing_id).with_for_update()
    )
    if listing is None or listing.owner_id != owner_id:
        raise ListingNotFoundError
    return listing


def _get_revision_for_listing(
    db: Session,
    listing_id: UUID,
    revision_id: UUID,
) -> ListingRevision:
    revision = db.scalar(
        select(ListingRevision)
        .where(
            ListingRevision.id == revision_id,
            ListingRevision.listing_id == listing_id,
        )
        .with_for_update()
    )
    if revision is None:
        raise ListingRevisionNotFoundError
    return revision


def get_listing_id_for_revision(
    db: Session,
    revision_id: UUID,
) -> UUID:
    listing_id = db.scalar(
        select(ListingRevision.listing_id).where(ListingRevision.id == revision_id)
    )
    if listing_id is None:
        raise ListingRevisionNotFoundError
    return listing_id


def get_listing_revisions(
    db: Session,
    listing_id: UUID,
    owner_id: UUID,
) -> list[ListingRevision]:
    listing = db.scalar(
        select(Listing.id).where(
            Listing.id == listing_id,
            Listing.owner_id == owner_id,
        )
    )

    if listing is None:
        raise ListingNotFoundError

    return list(
        db.scalars(
            select(ListingRevision)
            .where(ListingRevision.listing_id == listing_id)
            .order_by(ListingRevision.revision_number.desc())
        ).all()
    )


def _rollback_listing_revision_transaction(db: Session) -> None:
    try:
        db.rollback()
    except Exception:
        logger.exception("Failed to roll back listing revision transaction.")


def create_listing_revision(
    db: Session,
    listing_id: UUID,
    owner_id: UUID,
    based_on_revision_id: UUID | None = None,
) -> ListingRevision:
    try:
        listing = _get_owned_listing(db, listing_id, owner_id)
        if listing.lifecycle_status not in {"approved_unpaid", "published"}:
            raise ListingRevisionStateConflictError(
                "Only approved unpaid or published listings can be revised."
            )

        active_revision = db.scalar(
            select(ListingRevision.id).where(
                ListingRevision.listing_id == listing.id,
                ListingRevision.status.in_(("draft", "pending_review")),
            )
        )
        if active_revision is not None:
            raise ListingRevisionConflictError(
                "An active revision already exists for this listing."
            )

        base_snapshot = _listing_snapshot(listing)
        proposed_snapshot = base_snapshot.copy()
        supersedes_revision_id = None
        if based_on_revision_id is not None:
            rejected_revision = db.scalar(
                select(ListingRevision)
                .where(
                    ListingRevision.id == based_on_revision_id,
                    ListingRevision.listing_id == listing.id,
                )
                .with_for_update()
            )
            if rejected_revision is None:
                raise ListingRevisionNotFoundError
            if rejected_revision.status != "rejected":
                raise ListingRevisionStateConflictError(
                    "Only rejected revisions can be used as a correction."
                )
            validated_proposal = _validate_listing_snapshot(
                db,
                rejected_revision.proposed_snapshot,
            )
            proposed_snapshot = {
                field: (str(value) if isinstance(value, (UUID, Decimal)) else value)
                for field, value in validated_proposal.model_dump().items()
            }
            supersedes_revision_id = rejected_revision.id

        revision = ListingRevision(
            listing_id=listing.id,
            revision_number=_next_listing_revision_number(db, listing.id),
            created_by_id=owner_id,
            supersedes_revision_id=supersedes_revision_id,
            status="draft",
            base_listing_version=listing.content_version,
            snapshot_schema_version=LISTING_SNAPSHOT_SCHEMA_VERSION,
            base_snapshot=base_snapshot,
            proposed_snapshot=proposed_snapshot,
        )
        db.add(revision)
        db.flush()
        db.commit()
        db.refresh(revision)
        return revision
    except IntegrityError:
        _rollback_listing_revision_transaction(db)
        active_revision = db.scalar(
            select(ListingRevision.id).where(
                ListingRevision.listing_id == listing_id,
                ListingRevision.status.in_(("draft", "pending_review")),
            )
        )
        if active_revision is not None:
            raise ListingRevisionConflictError(
                "An active revision already exists for this listing."
            ) from None
        raise
    except Exception:
        _rollback_listing_revision_transaction(db)
        raise


def update_listing_revision(
    db: Session,
    listing_id: UUID,
    owner_id: UUID,
    revision_id: UUID,
    listing_data: ListingUpdate,
) -> ListingRevision:
    try:
        listing = _get_owned_listing(db, listing_id, owner_id)
        revision = _get_revision_for_listing(db, listing.id, revision_id)

        if revision.status != "draft":
            raise ListingRevisionStateConflictError(
                "Only draft revisions can be updated."
            )
        if revision.base_listing_version != listing.content_version:
            raise ListingRevisionConflictError(
                "The listing changed after this revision was created."
            )

        merged_snapshot = revision.proposed_snapshot.copy()
        merged_snapshot.update(listing_data.model_dump(exclude_unset=True))
        validated = _validate_listing_snapshot(db, merged_snapshot)
        revision.proposed_snapshot = {
            field: (str(value) if isinstance(value, (UUID, Decimal)) else value)
            for field, value in validated.model_dump().items()
        }
        revision.snapshot_schema_version = LISTING_SNAPSHOT_SCHEMA_VERSION
        db.commit()
        db.refresh(revision)
        return revision
    except Exception:
        _rollback_listing_revision_transaction(db)
        raise


def submit_listing_revision(
    db: Session,
    listing_id: UUID,
    owner_id: UUID,
    revision_id: UUID,
) -> ListingRevision:
    try:
        listing = _get_owned_listing(db, listing_id, owner_id)
        revision = _get_revision_for_listing(db, listing.id, revision_id)

        if revision.status != "draft":
            raise ListingRevisionStateConflictError(
                "Only draft revisions can be submitted."
            )
        if revision.base_listing_version != listing.content_version:
            raise ListingRevisionConflictError(
                "The listing changed after this revision was created."
            )

        validated = _validate_listing_snapshot(
            db,
            revision.proposed_snapshot,
            require_all_dynamic_fields=True,
        )
        revision.proposed_snapshot = {
            field: (str(value) if isinstance(value, (UUID, Decimal)) else value)
            for field, value in validated.model_dump().items()
        }
        revision.snapshot_schema_version = LISTING_SNAPSHOT_SCHEMA_VERSION
        revision.status = "pending_review"
        revision.submitted_at = datetime.now(UTC)
        db.commit()
        db.refresh(revision)
        return revision
    except Exception:
        _rollback_listing_revision_transaction(db)
        raise


def approve_listing_revision(
    db: Session,
    listing_id: UUID,
    revision_id: UUID,
    admin_id: UUID,
) -> ListingRevision:
    try:
        listing = db.scalar(
            select(Listing).where(Listing.id == listing_id).with_for_update()
        )
        if listing is None:
            raise ListingNotFoundError
        revision = _get_revision_for_listing(db, listing.id, revision_id)

        if revision.status != "pending_review":
            raise ListingRevisionStateConflictError(
                "Only pending revisions can be approved."
            )
        if listing.lifecycle_status not in {"approved_unpaid", "published"}:
            raise ListingRevisionStateConflictError(
                "The listing is no longer eligible for revision approval."
            )
        if revision.base_listing_version != listing.content_version:
            revision.status = "stale"
            revision.stale_at = datetime.now(UTC)
            revision.stale_reason = (
                "Listing content changed after this revision was created."
            )
            db.commit()
            db.refresh(revision)
            return revision

        validated = _validate_listing_snapshot(
            db,
            revision.proposed_snapshot,
            require_all_dynamic_fields=True,
        )

        for field in LISTING_REVISION_FIELDS:
            setattr(listing, field, getattr(validated, field))
        listing.content_version += 1
        revision.status = "applied"
        revision.decided_at = datetime.now(UTC)
        db.add(
            ListingRevisionReview(
                revision_id=revision.id,
                admin_id=admin_id,
                decision="approved",
                reason=None,
            )
        )
        db.commit()
        db.refresh(revision)
        return revision
    except Exception:
        _rollback_listing_revision_transaction(db)
        raise


def reject_listing_revision(
    db: Session,
    listing_id: UUID,
    revision_id: UUID,
    admin_id: UUID,
    reason: str,
) -> ListingRevision:
    try:
        listing = db.scalar(
            select(Listing).where(Listing.id == listing_id).with_for_update()
        )
        if listing is None:
            raise ListingNotFoundError
        revision = _get_revision_for_listing(db, listing.id, revision_id)

        if revision.status != "pending_review":
            raise ListingRevisionStateConflictError(
                "Only pending revisions can be rejected."
            )

        normalized_reason = reason.strip()
        if not normalized_reason or len(normalized_reason) > 1000:
            raise InvalidListingRevisionReviewReasonError(
                "A rejection reason between 1 and 1000 characters is required."
            )

        revision.status = "rejected"
        revision.decided_at = datetime.now(UTC)
        db.add(
            ListingRevisionReview(
                revision_id=revision.id,
                admin_id=admin_id,
                decision="rejected",
                reason=normalized_reason,
            )
        )
        db.commit()
        db.refresh(revision)
        return revision
    except Exception:
        _rollback_listing_revision_transaction(db)
        raise


def get_listing_photo_config(db: Session) -> ListingPhotoConfig:
    config = db.get(ListingPhotoConfig, 1)

    if config is None:
        raise ListingPhotoConfigNotFoundError

    return config


def update_listing_photo_config(
    db: Session,
    *,
    max_photos: int,
    reason: str,
    admin_id: UUID,
) -> ListingPhotoConfig:
    try:
        config = db.scalar(
            select(ListingPhotoConfig)
            .where(ListingPhotoConfig.id == 1)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        if config is None:
            raise ListingPhotoConfigNotFoundError

        if max_photos < settings.MIN_PHOTOS_PER_LISTING:
            raise ListingPhotoConfigMinimumError(
                "Maximum photos cannot be lower than the minimum "
                f"submission requirement of {settings.MIN_PHOTOS_PER_LISTING}."
            )

        if max_photos == config.max_photos:
            raise ListingPhotoConfigNoChangesError

        normalized_reason = reason.strip()
        if not normalized_reason:
            raise ValueError("A reason is required for configuration changes.")

        audit = ListingPhotoConfigAudit(
            max_photos_before=config.max_photos,
            max_photos_after=max_photos,
            reason=normalized_reason,
            changed_by=admin_id,
        )

        config.max_photos = max_photos
        config.updated_by = admin_id

        db.add(audit)
        db.commit()
        db.refresh(config)

        return config

    except (
        ListingPhotoConfigNotFoundError,
        ListingPhotoConfigNoChangesError,
        ListingPhotoConfigMinimumError,
        ValueError,
    ):
        db.rollback()
        raise

    except Exception:
        db.rollback()
        raise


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

        photo_config = db.get(ListingPhotoConfig, 1)
        if photo_config is None:
            raise ListingPhotoConfigNotFoundError

        if photo_count >= photo_config.max_photos:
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
    requested_locale: str,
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
    _validate_dynamic_field_values(
        db,
        listing_data.property_type_id,
        listing_data.dynamic_fields,
    )
    _validate_listing_text_fields(
        title=listing_data.title,
        description=listing_data.description,
        location_detail=listing_data.location_detail,
    )
    _validate_rental_period(
        db,
        listing_data.property_type_id,
        listing_data.rent_period,
    )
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
        title=listing_data.title,
        description_locale=listing_data.description_locale,
        rent_amount=listing_data.rent_amount,
        rent_period=listing_data.rent_period,
        size_sqm=listing_data.size_sqm,
        seating_capacity=listing_data.seating_capacity,
        description=listing_data.description,
        location_detail=listing_data.location_detail,
        lifecycle_status="draft",
        availability_status="available",
        dynamic_fields=listing_data.dynamic_fields,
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


def _validate_rental_period(
    db: Session,
    property_type_id: UUID,
    rent_period: str,
) -> None:
    is_allowed = db.scalar(
        select(PropertyTypeRentalPeriod.id).where(
            PropertyTypeRentalPeriod.property_type_id == property_type_id,
            PropertyTypeRentalPeriod.period == rent_period,
            PropertyTypeRentalPeriod.is_active.is_(True),
        )
    )

    if is_allowed is None:
        raise InvalidRentalPeriodError(
            "Rental period is not enabled for this property type."
        )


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
        effective_dynamic_fields = updates.get(
            "dynamic_fields",
            listing.dynamic_fields,
        )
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

        _validate_dynamic_field_values(
            db,
            effective_property_type_id,
            effective_dynamic_fields,
        )
        _validate_listing_text_fields(
            title=updates.get("title", listing.title),
            description=updates.get("description", listing.description),
            location_detail=updates.get("location_detail", listing.location_detail),
        )

        if "property_type_id" in updates or "rent_period" in updates:
            effective_rent_period = updates.get(
                "rent_period",
                listing.rent_period,
            )
            _validate_rental_period(
                db,
                effective_property_type_id,
                effective_rent_period,
            )

        if "area_id" in updates:
            _get_active_area(db, updates["area_id"])

        base_snapshot = _listing_snapshot(listing)
        changed_content = any(
            getattr(listing, field) != value for field, value in updates.items()
        )
        base_version = listing.content_version
        for field, value in updates.items():
            setattr(listing, field, value)

        if changed_content:
            listing.content_version += 1
            db.add(
                ListingRevision(
                    listing_id=listing.id,
                    revision_number=_next_listing_revision_number(db, listing.id),
                    created_by_id=owner_id,
                    status="applied",
                    base_listing_version=base_version,
                    snapshot_schema_version=LISTING_SNAPSHOT_SCHEMA_VERSION,
                    base_snapshot=base_snapshot,
                    proposed_snapshot=_listing_snapshot(listing),
                )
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


def update_listing_availability(
    db: Session,
    listing_id: UUID,
    owner_id: UUID,
    availability_status: AvailabilityStatus,
) -> Listing:
    try:
        listing = _get_owned_listing(db, listing_id, owner_id)
        if listing.lifecycle_status != "published":
            raise ListingAvailabilityStateConflictError(
                "Only published listings can change availability."
            )

        if listing.availability_status == availability_status:
            db.commit()
            db.refresh(listing)
            return listing

        # rented_at is rental history: once set it is never cleared, so going
        # through "unavailable" cannot reopen a rented listing without payment.
        has_been_rented = (
            listing.rented_at is not None or listing.availability_status == "rented"
        )
        if availability_status == "available" and has_been_rented:
            raise ListingAvailabilityStateConflictError(
                "A rented listing cannot be made available without a new "
                "listing payment."
            )

        listing.availability_status = availability_status
        if availability_status == "rented" and listing.rented_at is None:
            listing.rented_at = datetime.now(UTC)
        db.commit()
        db.refresh(listing)
        return listing
    except Exception:
        try:
            db.rollback()
        except Exception:
            logger.exception("Failed to roll back listing availability transaction.")
        raise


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

        property_type = _get_active_property_type(
            db,
            listing.property_type_id,
        )
        _get_active_area(db, listing.area_id)
        _validate_rental_period(
            db,
            listing.property_type_id,
            listing.rent_period,
        )

        if (
            listing.seating_capacity is not None
            and property_type.category.slug != "halls"
        ):
            raise InvalidSeatingCapacityError(
                "Seating capacity is only allowed for halls."
            )

        _validate_dynamic_field_values(
            db,
            listing.property_type_id,
            listing.dynamic_fields,
            require_all=True,
        )
        _validate_listing_text_fields(
            title=listing.title,
            description=listing.description,
            location_detail=listing.location_detail,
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

            if fee_plan is not None and fee_plan.amount == 0:
                now = datetime.now(UTC)
                next_status = "published"
                listing.expires_at = now + timedelta(days=fee_plan.validity_days)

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
            User.status == "active",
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


def _get_public_listing_promotions(
    db: Session,
    listing_ids: list[UUID],
    now: datetime,
) -> dict[UUID, PublicListingPromotion]:
    if not listing_ids:
        return {}

    rows = db.execute(
        select(ListingPromotion, PromotionType)
        .join(
            PromotionType,
            ListingPromotion.promotion_type_id == PromotionType.id,
        )
        .where(
            ListingPromotion.listing_id.in_(listing_ids),
            ListingPromotion.status == "active",
            ListingPromotion.expires_at > now,
        )
    ).all()

    return {
        promotion.listing_id: PublicListingPromotion(
            code=promotion_type.code,
            display_name=promotion_type.display_name,
            expires_at=promotion.expires_at,
        )
        for promotion, promotion_type in rows
    }


def _build_public_listing(
    row,
    locale: str,
    photos: list[ListingPhoto],
    promotion: PublicListingPromotion | None = None,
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
        title=listing.title,
        description_locale=listing.description_locale,
        rent_amount=listing.rent_amount,
        rent_period=listing.rent_period,
        availability_status=listing.availability_status,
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
        is_promoted=promotion is not None,
        promotion=promotion,
        created_at=listing.created_at,
    )


def _not_held_condition(now: datetime):
    return or_(Listing.hold_expires_at.is_(None), Listing.hold_expires_at <= now)


def _public_available_listing_condition(now: datetime):
    return and_(
        Listing.lifecycle_status == "published",
        Listing.availability_status == "available",
        or_(Listing.expires_at.is_(None), Listing.expires_at > now),
        _not_held_condition(now),
    )


def _recently_rented_listing_condition(now: datetime):
    cutoff = now - timedelta(days=settings.RECENTLY_RENTED_DISPLAY_DAYS)
    return and_(
        Listing.lifecycle_status == "published",
        Listing.availability_status == "rented",
        Listing.rented_at.is_not(None),
        Listing.rented_at >= cutoff,
        Listing.rented_at <= now,
        _not_held_condition(now),
    )


def _public_listing_visibility_condition(now: datetime):
    return or_(
        _public_available_listing_condition(now),
        _recently_rented_listing_condition(now),
    )


def get_public_listings(
    db: Session,
    locale: ListingLocale | None = None,
) -> list[PublicListingResponse]:
    now = datetime.now(UTC)

    has_active_promotion = exists(
        select(1).where(
            ListingPromotion.listing_id == Listing.id,
            ListingPromotion.status == "active",
            ListingPromotion.expires_at > now,
        )
    )

    statement = (
        _public_listing_statement()
        .where(_public_available_listing_condition(now))
        .order_by(
            case(
                (has_active_promotion, 0),
                else_=1,
            ),
            Listing.created_at.desc(),
            Listing.id.desc(),
        )
    )

    rows = db.execute(statement).all()
    listing_ids = [row[0].id for row in rows]

    photos_by_listing_id = _get_public_listing_photos(
        db,
        listing_ids,
    )
    promotions_by_listing_id = _get_public_listing_promotions(
        db,
        listing_ids,
        now,
    )

    return [
        _build_public_listing(
            row,
            locale or row[5].primary_language,
            photos_by_listing_id[row[0].id],
            promotions_by_listing_id.get(row[0].id),
        )
        for row in rows
    ]


def get_public_listing(
    db: Session,
    listing_id: UUID,
    locale: ListingLocale | None = None,
) -> PublicListingResponse | None:
    now = datetime.now(UTC)

    statement = _public_listing_statement().where(
        Listing.id == listing_id,
        _public_listing_visibility_condition(now),
    )

    row = db.execute(statement).first()

    if row is None:
        return None

    photos_by_listing_id = _get_public_listing_photos(db, [row[0].id])
    promotions_by_listing_id = _get_public_listing_promotions(
        db,
        [row[0].id],
        now,
    )

    return _build_public_listing(
        row,
        locale or row[5].primary_language,
        photos_by_listing_id[row[0].id],
        promotions_by_listing_id.get(row[0].id),
    )


def get_recently_rented_listings(
    db: Session,
    locale: ListingLocale | None = None,
) -> list[PublicListingResponse]:
    now = datetime.now(UTC)

    statement = (
        _public_listing_statement()
        .where(_recently_rented_listing_condition(now))
        .order_by(Listing.rented_at.desc(), Listing.id.desc())
    )

    rows = db.execute(statement).all()
    photos_by_listing_id = _get_public_listing_photos(
        db,
        [row[0].id for row in rows],
    )
    promotions_by_listing_id = _get_public_listing_promotions(
        db,
        [row[0].id for row in rows],
        now,
    )

    return [
        _build_public_listing(
            row,
            locale or row[5].primary_language,
            photos_by_listing_id[row[0].id],
            promotions_by_listing_id.get(row[0].id),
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


def get_pending_listing_revisions(
    db: Session,
) -> list[AdminListingRevisionResponse]:
    statement = (
        select(ListingRevision, Listing, User)
        .join(Listing, ListingRevision.listing_id == Listing.id)
        .join(User, Listing.owner_id == User.id)
        .where(ListingRevision.status == "pending_review")
        .order_by(
            ListingRevision.submitted_at.asc().nullslast(),
            ListingRevision.id.asc(),
        )
    )
    rows = db.execute(statement).all()

    return [
        AdminListingRevisionResponse(
            id=revision.id,
            listing_id=revision.listing_id,
            revision_number=revision.revision_number,
            supersedes_revision_id=revision.supersedes_revision_id,
            status=revision.status,
            base_listing_version=revision.base_listing_version,
            snapshot_schema_version=revision.snapshot_schema_version,
            created_at=revision.created_at,
            submitted_at=revision.submitted_at,
            owner={
                "id": owner.id,
                "full_name": owner.full_name,
                "phone_number": owner.phone_number,
                "email": owner.email,
            },
            current_snapshot=_listing_snapshot(listing),
            proposed_snapshot=revision.proposed_snapshot,
        )
        for revision, listing, owner in rows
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
