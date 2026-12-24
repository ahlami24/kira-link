import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from unittest.mock import Mock
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import func, select

from app.core.config import settings
from app.modules.catalogue.models import PropertyCategory, PropertyType
from app.modules.listings.models import (
    Listing,
    ListingPhoto,
    ListingPhotoConfig,
)
from app.modules.listings.photo_validation import (
    InvalidPhotoError,
    UnsupportedPhotoFormatError,
)
from app.modules.listings.service import (
    InvalidListingPhotoOrderError,
    ListingPhotoNotFoundError,
    ListingPhotoStateConflictError,
    delete_listing_photo,
    get_listing_photo,
    reorder_listing_photos,
    replace_listing_photo,
    upload_listing_photo,
)
from app.modules.locations.models import Area, Neighborhood, Town
from app.modules.users.models import User


class FakeStorage:
    def __init__(self):
        self.saved = {}
        self.deleted = []
        self.save_error = None
        self.save_error_after_write = None
        self.delete_error = None
        self.read_error = None
        self.read_keys = []

    def save(self, key, content):
        if self.save_error is not None:
            raise self.save_error
        self.saved[key] = content
        if self.save_error_after_write is not None:
            raise self.save_error_after_write

    def delete(self, key):
        self.deleted.append(key)
        if self.delete_error is not None:
            raise self.delete_error
        self.saved.pop(key, None)

    def read(self, key):
        self.read_keys.append(key)
        if self.read_error is not None:
            raise self.read_error
        try:
            return self.saved[key]
        except KeyError:
            raise FileNotFoundError(key) from None


def create_listing(db_session, lifecycle_status="draft"):
    owner = User(
        full_name="Photo Owner",
        phone_number="+251911000010",
        password_hash="test-password-hash",
    )
    category = PropertyCategory(slug="residential", is_active=True)
    town = Town(slug="test-town", is_active=True)
    db_session.add_all([owner, category, town])
    db_session.flush()

    property_type = PropertyType(
        category_id=category.id,
        slug="test-property",
        is_active=True,
    )
    neighborhood = Neighborhood(
        town_id=town.id,
        slug="test-neighborhood",
        is_active=True,
    )
    db_session.add_all([property_type, neighborhood])
    db_session.flush()

    area = Area(
        neighborhood_id=neighborhood.id,
        slug="test-area",
        is_active=True,
    )
    db_session.add(area)
    db_session.flush()

    listing = Listing(
        owner_id=owner.id,
        property_type_id=property_type.id,
        area_id=area.id,
        rent_amount=Decimal("1000.00"),
        description="Photo upload test listing.",
        lifecycle_status=lifecycle_status,
        availability_status="available",
    )
    db_session.add(listing)
    db_session.commit()

    return owner, listing


def add_listing_photos(db_session, listing, storage, count):
    photos = [
        ListingPhoto(
            listing_id=listing.id,
            storage_key=f"listings/{listing.id}/photo-{position}",
            position=position,
        )
        for position in range(count)
    ]
    db_session.add_all(photos)
    db_session.commit()

    for photo in photos:
        storage.saved[photo.storage_key] = b"photo"

    return photos


def create_image_bytes(image_format):
    image = Image.new("RGB", (2, 2), color="red")
    output = BytesIO()
    image.save(output, format=image_format)
    return output.getvalue()


def test_upload_persists_photo_metadata_and_storage_object(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()

    photo = upload_listing_photo(
        db_session,
        listing.id,
        owner.id,
        b"validated image bytes",
        storage,
    )

    persisted_photo = db_session.get(ListingPhoto, photo.id)
    assert persisted_photo is not None
    assert persisted_photo.listing_id == listing.id
    assert persisted_photo.position == 0
    assert persisted_photo.created_at is not None
    assert persisted_photo.storage_key in storage.saved
    assert storage.saved[persisted_photo.storage_key] == b"validated image bytes"


def test_upload_assigns_sequential_photo_positions(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()

    photos = [
        upload_listing_photo(
            db_session,
            listing.id,
            owner.id,
            f"photo {position}".encode(),
            storage,
        )
        for position in range(3)
    ]

    assert [photo.position for photo in photos] == [0, 1, 2]


def test_upload_rejects_pending_review_listing(db_session):
    owner, listing = create_listing(db_session, lifecycle_status="pending_review")
    storage = FakeStorage()

    with pytest.raises(ListingPhotoStateConflictError):
        upload_listing_photo(
            db_session,
            listing.id,
            owner.id,
            b"validated image bytes",
            storage,
        )

    assert storage.saved == {}


def test_storage_save_failure_does_not_create_photo_record(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    storage.save_error = RuntimeError("storage unavailable")

    with pytest.raises(RuntimeError, match="storage unavailable"):
        upload_listing_photo(
            db_session,
            listing.id,
            owner.id,
            b"validated image bytes",
            storage,
        )

    photo_count = db_session.scalar(select(func.count()).select_from(ListingPhoto))
    assert photo_count == 0


def test_storage_save_exception_after_write_attempts_cleanup_and_is_preserved(
    db_session,
):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    storage_error = RuntimeError("storage save timed out")
    storage.save_error_after_write = storage_error

    with pytest.raises(RuntimeError) as exc_info:
        upload_listing_photo(
            db_session,
            listing.id,
            owner.id,
            b"validated image bytes",
            storage,
        )

    assert exc_info.value is storage_error
    assert len(storage.deleted) == 1
    assert storage.deleted[0] not in storage.saved
    assert db_session.scalar(select(func.count()).select_from(ListingPhoto)) == 0


def test_cleanup_failure_does_not_hide_storage_save_exception(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    storage_error = RuntimeError("storage save timed out")
    storage.save_error_after_write = storage_error
    storage.delete_error = RuntimeError("storage cleanup failed")

    with pytest.raises(RuntimeError) as exc_info:
        upload_listing_photo(
            db_session,
            listing.id,
            owner.id,
            b"validated image bytes",
            storage,
        )

    assert exc_info.value is storage_error
    assert len(storage.deleted) == 1
    assert storage.deleted[0] in storage.saved


def test_database_failure_cleans_up_saved_object(db_session, monkeypatch):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    database_error = RuntimeError("database persistence failed")
    monkeypatch.setattr(db_session, "commit", Mock(side_effect=database_error))

    with pytest.raises(RuntimeError) as exc_info:
        upload_listing_photo(
            db_session,
            listing.id,
            owner.id,
            b"validated image bytes",
            storage,
        )

    assert exc_info.value is database_error
    assert len(storage.saved) == 0
    assert len(storage.deleted) == 1
    assert db_session.scalar(select(func.count()).select_from(ListingPhoto)) == 0


def test_rollback_failure_does_not_hide_database_failure_or_skip_cleanup(
    db_session,
    monkeypatch,
    caplog,
):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()

    database_error = RuntimeError("database persistence failed")
    rollback_error = RuntimeError("database rollback failed")

    monkeypatch.setattr(db_session, "commit", Mock(side_effect=database_error))
    monkeypatch.setattr(db_session, "rollback", Mock(side_effect=rollback_error))

    with caplog.at_level(logging.ERROR, logger="app.modules.listings.service"):
        with pytest.raises(RuntimeError) as exc_info:
            upload_listing_photo(
                db_session,
                listing.id,
                owner.id,
                b"validated image bytes",
                storage,
            )

    # The original database error must remain the propagated exception.
    assert exc_info.value is database_error

    # Storage cleanup must still happen despite rollback failure.
    assert len(storage.deleted) == 1
    assert len(storage.saved) == 0

    # The rollback failure must be logged.
    assert "Failed to roll back photo upload transaction." in caplog.text
    assert "database rollback failed" in caplog.text


def test_cleanup_failure_is_logged_without_hiding_database_failure(
    db_session,
    monkeypatch,
    caplog,
):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    database_error = RuntimeError("database persistence failed")
    storage.delete_error = RuntimeError("storage cleanup failed")
    monkeypatch.setattr(db_session, "commit", Mock(side_effect=database_error))

    with caplog.at_level(logging.ERROR, logger="app.modules.listings.service"):
        with pytest.raises(RuntimeError) as exc_info:
            upload_listing_photo(
                db_session,
                listing.id,
                owner.id,
                b"validated image bytes",
                storage,
            )

    assert exc_info.value is database_error
    storage_key = next(iter(storage.saved))
    assert storage_key in caplog.text
    assert "Failed to clean up uploaded photo" in caplog.text
    assert "database persistence failed" in caplog.text


def test_reorders_photos_and_preserves_photo_metadata(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photos = add_listing_photos(db_session, listing, storage, count=3)
    original_metadata = {
        photo.id: (photo.storage_key, photo.created_at) for photo in photos
    }
    photo_ids = [photos[2].id, photos[0].id, photos[1].id]

    reordered_photos = reorder_listing_photos(
        db_session,
        listing.id,
        owner.id,
        photo_ids,
    )

    assert [photo.id for photo in reordered_photos] == photo_ids
    assert [photo.position for photo in reordered_photos] == [0, 1, 2]
    persisted_photos = db_session.scalars(
        select(ListingPhoto)
        .where(ListingPhoto.listing_id == listing.id)
        .order_by(ListingPhoto.position)
    ).all()
    assert [photo.id for photo in persisted_photos] == photo_ids
    for photo in persisted_photos:
        storage_key, created_at = original_metadata[photo.id]
        assert photo.storage_key == storage_key
        assert photo.created_at == created_at


def test_reorder_rejects_duplicate_photo_ids(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photos = add_listing_photos(db_session, listing, storage, count=3)

    with pytest.raises(InvalidListingPhotoOrderError):
        reorder_listing_photos(
            db_session,
            listing.id,
            owner.id,
            [photos[0].id, photos[0].id, photos[1].id],
        )


def test_reorder_rejects_missing_photo_ids(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photos = add_listing_photos(db_session, listing, storage, count=3)

    with pytest.raises(InvalidListingPhotoOrderError):
        reorder_listing_photos(
            db_session,
            listing.id,
            owner.id,
            [photos[0].id, photos[1].id],
        )


def test_reorder_rejects_photo_id_from_another_listing(db_session):
    owner, listing = create_listing(db_session)
    other_listing = Listing(
        owner_id=owner.id,
        property_type_id=listing.property_type_id,
        area_id=listing.area_id,
        rent_amount=Decimal("1000.00"),
        description="Second photo upload test listing.",
        lifecycle_status="draft",
        availability_status="available",
    )
    db_session.add(other_listing)
    db_session.commit()
    storage = FakeStorage()
    photos = add_listing_photos(db_session, listing, storage, count=3)
    foreign_photo = add_listing_photos(db_session, other_listing, storage, count=1)[0]

    with pytest.raises(InvalidListingPhotoOrderError):
        reorder_listing_photos(
            db_session,
            listing.id,
            owner.id,
            [photos[0].id, photos[1].id, foreign_photo.id],
        )


def test_reorder_unknown_listing_raises_not_found(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photos = add_listing_photos(db_session, listing, storage, count=3)

    with pytest.raises(ListingPhotoNotFoundError):
        reorder_listing_photos(
            db_session,
            uuid4(),
            owner.id,
            [photo.id for photo in photos],
        )


def test_reorder_listing_rejects_non_owner(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photos = add_listing_photos(db_session, listing, storage, count=3)

    with pytest.raises(ListingPhotoNotFoundError):
        reorder_listing_photos(
            db_session,
            listing.id,
            uuid4(),
            [photo.id for photo in photos],
        )


@pytest.mark.parametrize(
    "lifecycle_status",
    ["pending_review", "approved_unpaid", "published", "expired", "archived"],
)
def test_reorder_rejects_disallowed_listing_lifecycle(
    db_session,
    lifecycle_status,
):
    owner, listing = create_listing(db_session, lifecycle_status=lifecycle_status)
    storage = FakeStorage()
    photos = add_listing_photos(db_session, listing, storage, count=3)

    with pytest.raises(ListingPhotoStateConflictError):
        reorder_listing_photos(
            db_session,
            listing.id,
            owner.id,
            [photo.id for photo in photos],
        )


def test_reorder_database_failure_rolls_back_positions(db_session, monkeypatch):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photos = add_listing_photos(db_session, listing, storage, count=3)
    original_positions = {photo.id: photo.position for photo in photos}
    database_error = RuntimeError("database commit failed")
    monkeypatch.setattr(db_session, "commit", Mock(side_effect=database_error))

    with pytest.raises(RuntimeError) as exc_info:
        reorder_listing_photos(
            db_session,
            listing.id,
            owner.id,
            [photos[2].id, photos[0].id, photos[1].id],
        )

    assert exc_info.value is database_error
    persisted_photos = db_session.scalars(
        select(ListingPhoto).where(ListingPhoto.listing_id == listing.id)
    ).all()
    assert {photo.id: photo.position for photo in persisted_photos} == (
        original_positions
    )


def test_replace_photo_preserves_metadata_and_swaps_storage_object(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photos = add_listing_photos(db_session, listing, storage, count=2)
    photo = photos[1]
    old_storage_key = photo.storage_key
    old_content = storage.saved[old_storage_key]
    new_content = b"replacement image content"

    replaced_photo = replace_listing_photo(
        db_session,
        listing.id,
        owner.id,
        photo.id,
        new_content,
        storage,
    )

    persisted_photo = db_session.get(ListingPhoto, photo.id)
    assert replaced_photo.id == photo.id
    assert replaced_photo.position == photo.position == 1
    assert persisted_photo is not None
    assert persisted_photo.id == photo.id
    assert persisted_photo.position == 1
    assert persisted_photo.storage_key != old_storage_key
    assert persisted_photo.storage_key in storage.saved
    assert storage.saved[persisted_photo.storage_key] == new_content
    assert old_storage_key not in storage.saved
    assert storage.deleted == [old_storage_key]
    assert old_content == b"photo"


def test_replace_photo_works_at_maximum_photo_count(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    config = db_session.get(ListingPhotoConfig, 1)
    config.max_photos = 5
    db_session.commit()
    photos = add_listing_photos(
        db_session,
        listing,
        storage,
        count=config.max_photos,
    )

    replaced_photo = replace_listing_photo(
        db_session,
        listing.id,
        owner.id,
        photos[0].id,
        b"replacement content",
        storage,
    )

    assert replaced_photo.id == photos[0].id
    assert db_session.scalar(select(func.count()).select_from(ListingPhoto)) == (
        config.max_photos
    )


def test_replace_unknown_listing_raises_not_found(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]

    with pytest.raises(ListingPhotoNotFoundError):
        replace_listing_photo(
            db_session,
            uuid4(),
            owner.id,
            photo.id,
            b"replacement content",
            storage,
        )

    assert storage.deleted == []
    assert db_session.get(ListingPhoto, photo.id).storage_key == photo.storage_key


def test_replace_photo_rejects_non_owner(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]

    with pytest.raises(ListingPhotoNotFoundError):
        replace_listing_photo(
            db_session,
            listing.id,
            uuid4(),
            photo.id,
            b"replacement content",
            storage,
        )

    assert storage.deleted == []
    assert db_session.get(ListingPhoto, photo.id).storage_key == photo.storage_key


def test_replace_unknown_photo_raises_not_found(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()

    with pytest.raises(ListingPhotoNotFoundError):
        replace_listing_photo(
            db_session,
            listing.id,
            owner.id,
            uuid4(),
            b"replacement content",
            storage,
        )

    assert storage.deleted == []


def test_replace_photo_from_another_listing_raises_not_found(db_session):
    owner, listing = create_listing(db_session)
    other_listing = Listing(
        owner_id=owner.id,
        property_type_id=listing.property_type_id,
        area_id=listing.area_id,
        rent_amount=Decimal("1000.00"),
        description="Second photo upload test listing.",
        lifecycle_status="draft",
        availability_status="available",
    )
    db_session.add(other_listing)
    db_session.commit()
    storage = FakeStorage()
    photo = add_listing_photos(db_session, other_listing, storage, count=1)[0]

    with pytest.raises(ListingPhotoNotFoundError):
        replace_listing_photo(
            db_session,
            listing.id,
            owner.id,
            photo.id,
            b"replacement content",
            storage,
        )

    assert storage.deleted == []
    assert db_session.get(ListingPhoto, photo.id).storage_key == photo.storage_key


@pytest.mark.parametrize(
    "lifecycle_status",
    ["pending_review", "approved_unpaid", "published", "expired", "archived"],
)
def test_replace_rejects_disallowed_listing_lifecycle(
    db_session,
    lifecycle_status,
):
    owner, listing = create_listing(db_session, lifecycle_status=lifecycle_status)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]

    with pytest.raises(ListingPhotoStateConflictError):
        replace_listing_photo(
            db_session,
            listing.id,
            owner.id,
            photo.id,
            b"replacement content",
            storage,
        )

    assert storage.deleted == []
    assert db_session.get(ListingPhoto, photo.id).storage_key == photo.storage_key


def test_replace_storage_save_failure_preserves_existing_photo(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]
    old_storage_key = photo.storage_key
    storage_error = RuntimeError("storage unavailable")
    storage.save_error = storage_error

    with pytest.raises(RuntimeError) as exc_info:
        replace_listing_photo(
            db_session,
            listing.id,
            owner.id,
            photo.id,
            b"replacement content",
            storage,
        )

    assert exc_info.value is storage_error
    assert db_session.get(ListingPhoto, photo.id).storage_key == old_storage_key
    assert storage.saved[old_storage_key] == b"photo"
    assert len(storage.deleted) == 1
    assert storage.deleted[0] != old_storage_key
    assert storage.deleted[0] not in storage.saved


def test_replace_save_failure_after_write_cleans_new_object(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]
    old_storage_key = photo.storage_key
    storage_error = RuntimeError("storage save timed out")
    storage.save_error_after_write = storage_error

    with pytest.raises(RuntimeError) as exc_info:
        replace_listing_photo(
            db_session,
            listing.id,
            owner.id,
            photo.id,
            b"replacement content",
            storage,
        )

    assert exc_info.value is storage_error
    assert db_session.get(ListingPhoto, photo.id).storage_key == old_storage_key
    assert storage.saved == {old_storage_key: b"photo"}
    assert len(storage.deleted) == 1
    assert storage.deleted[0] != old_storage_key


def test_replace_database_failure_rolls_back_and_cleans_new_object(
    db_session,
    monkeypatch,
):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]
    old_storage_key = photo.storage_key
    database_error = RuntimeError("database commit failed")
    monkeypatch.setattr(db_session, "commit", Mock(side_effect=database_error))

    with pytest.raises(RuntimeError) as exc_info:
        replace_listing_photo(
            db_session,
            listing.id,
            owner.id,
            photo.id,
            b"replacement content",
            storage,
        )

    assert exc_info.value is database_error
    assert db_session.get(ListingPhoto, photo.id).storage_key == old_storage_key
    assert storage.saved == {old_storage_key: b"photo"}
    assert len(storage.deleted) == 1
    assert storage.deleted[0] != old_storage_key


def test_replace_rollback_failure_does_not_hide_database_failure_or_skip_cleanup(
    db_session,
    monkeypatch,
    caplog,
):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]
    old_storage_key = photo.storage_key
    database_error = RuntimeError("database commit failed")
    rollback_error = RuntimeError("database rollback failed")
    monkeypatch.setattr(db_session, "commit", Mock(side_effect=database_error))
    monkeypatch.setattr(db_session, "rollback", Mock(side_effect=rollback_error))

    with caplog.at_level(logging.ERROR, logger="app.modules.listings.service"):
        with pytest.raises(RuntimeError) as exc_info:
            replace_listing_photo(
                db_session,
                listing.id,
                owner.id,
                photo.id,
                b"replacement content",
                storage,
            )

    assert exc_info.value is database_error
    assert len(storage.deleted) == 1
    assert storage.deleted[0] != old_storage_key
    assert storage.deleted[0] not in storage.saved
    assert "Failed to roll back photo replacement transaction." in caplog.text
    assert "database rollback failed" in caplog.text


def test_old_photo_delete_failure_is_logged_after_successful_replacement(
    db_session,
    caplog,
):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]
    old_storage_key = photo.storage_key
    storage.delete_error = RuntimeError("storage delete failed")

    with caplog.at_level(logging.ERROR, logger="app.modules.listings.service"):
        replaced_photo = replace_listing_photo(
            db_session,
            listing.id,
            owner.id,
            photo.id,
            b"replacement content",
            storage,
        )

    assert replaced_photo.storage_key != old_storage_key
    assert db_session.get(ListingPhoto, photo.id).storage_key == (
        replaced_photo.storage_key
    )
    assert old_storage_key in storage.saved
    assert storage.saved[replaced_photo.storage_key] == b"replacement content"
    assert storage.deleted == [old_storage_key]
    assert old_storage_key in caplog.text
    assert "Failed to delete old stored photo" in caplog.text


def test_delete_removes_photo_metadata_and_storage_object(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]

    delete_listing_photo(db_session, listing.id, photo.id, owner.id, storage)

    assert db_session.get(ListingPhoto, photo.id) is None
    assert storage.deleted == [photo.storage_key]
    assert photo.storage_key not in storage.saved


@pytest.mark.parametrize("deleted_position", [0, 1, 3])
def test_delete_compacts_remaining_photo_positions(
    db_session,
    deleted_position,
):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photos = add_listing_photos(db_session, listing, storage, count=4)
    deleted_photo = photos[deleted_position]

    delete_listing_photo(
        db_session,
        listing.id,
        deleted_photo.id,
        owner.id,
        storage,
    )

    remaining = db_session.scalars(
        select(ListingPhoto)
        .where(ListingPhoto.listing_id == listing.id)
        .order_by(ListingPhoto.position)
    ).all()
    assert [photo.position for photo in remaining] == [0, 1, 2]
    assert [photo.id for photo in remaining] == [
        photo.id for photo in photos if photo.id != deleted_photo.id
    ]


def test_delete_unknown_listing_raises_not_found(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]

    with pytest.raises(ListingPhotoNotFoundError):
        delete_listing_photo(db_session, uuid4(), photo.id, owner.id, storage)

    assert storage.deleted == []
    assert db_session.get(ListingPhoto, photo.id) is not None


def test_delete_listing_for_non_owner_raises_not_found(db_session):
    owner, listing = create_listing(db_session)
    other_owner = User(
        full_name="Other Owner",
        phone_number="+251911000011",
        password_hash="test-password-hash",
    )
    db_session.add(other_owner)
    db_session.commit()
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]

    with pytest.raises(ListingPhotoNotFoundError):
        delete_listing_photo(db_session, listing.id, photo.id, other_owner.id, storage)

    assert storage.deleted == []
    assert db_session.get(ListingPhoto, photo.id) is not None


def test_delete_unknown_photo_raises_not_found(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()

    with pytest.raises(ListingPhotoNotFoundError):
        delete_listing_photo(db_session, listing.id, uuid4(), owner.id, storage)

    assert storage.deleted == []


def test_delete_photo_from_another_listing_raises_not_found(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    second_listing = Listing(
        owner_id=owner.id,
        property_type_id=listing.property_type_id,
        area_id=listing.area_id,
        rent_amount=Decimal("1000.00"),
        description="Second photo upload test listing.",
        lifecycle_status="draft",
        availability_status="available",
    )
    db_session.add(second_listing)
    db_session.commit()
    photo = add_listing_photos(db_session, second_listing, storage, count=1)[0]

    with pytest.raises(ListingPhotoNotFoundError):
        delete_listing_photo(db_session, listing.id, photo.id, owner.id, storage)

    assert storage.deleted == []
    assert db_session.get(ListingPhoto, photo.id) is not None


@pytest.mark.parametrize(
    "lifecycle_status",
    ["pending_review", "approved_unpaid", "published", "expired", "archived"],
)
def test_delete_rejects_disallowed_lifecycle_statuses(
    db_session,
    lifecycle_status,
):
    owner, listing = create_listing(db_session, lifecycle_status=lifecycle_status)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]

    with pytest.raises(ListingPhotoStateConflictError):
        delete_listing_photo(db_session, listing.id, photo.id, owner.id, storage)

    assert storage.deleted == []
    assert db_session.get(ListingPhoto, photo.id) is not None


def test_delete_database_failure_rolls_back_without_deleting_storage(
    db_session,
    monkeypatch,
):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photos = add_listing_photos(db_session, listing, storage, count=3)
    database_error = RuntimeError("database commit failed")
    monkeypatch.setattr(db_session, "commit", Mock(side_effect=database_error))

    with pytest.raises(RuntimeError) as exc_info:
        delete_listing_photo(
            db_session,
            listing.id,
            photos[1].id,
            owner.id,
            storage,
        )

    assert exc_info.value is database_error
    assert storage.deleted == []
    remaining = db_session.scalars(
        select(ListingPhoto)
        .where(ListingPhoto.listing_id == listing.id)
        .order_by(ListingPhoto.position)
    ).all()
    assert [photo.position for photo in remaining] == [0, 1, 2]
    assert {photo.id for photo in remaining} == {photo.id for photo in photos}


def test_delete_storage_failure_is_logged_after_database_success(
    db_session,
    caplog,
):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    storage.delete_error = RuntimeError("storage unavailable")
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]

    with caplog.at_level(logging.ERROR, logger="app.modules.listings.service"):
        result = delete_listing_photo(
            db_session,
            listing.id,
            photo.id,
            owner.id,
            storage,
        )

    assert result is None
    assert db_session.get(ListingPhoto, photo.id) is None
    assert storage.deleted == [photo.storage_key]
    assert photo.storage_key in caplog.text
    assert "Failed to delete stored photo" in caplog.text


def test_owner_can_retrieve_private_listing_photo(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]
    content = create_image_bytes("JPEG")
    storage.saved[photo.storage_key] = content

    result = get_listing_photo(
        db_session,
        listing.id,
        photo.id,
        owner.id,
        storage,
    )

    assert result == (content, "image/jpeg")
    assert storage.read_keys == [photo.storage_key]


def test_admin_can_retrieve_pending_review_listing_photo(db_session):
    _, listing = create_listing(db_session, lifecycle_status="pending_review")
    admin = User(
        full_name="Photo Admin",
        phone_number="+251911000019",
        password_hash="test-password-hash",
        is_admin=True,
    )
    db_session.add(admin)
    db_session.commit()
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]
    content = create_image_bytes("JPEG")
    storage.saved[photo.storage_key] = content

    result = get_listing_photo(
        db_session,
        listing.id,
        photo.id,
        admin.id,
        storage,
        current_user_is_admin=True,
    )

    assert result == (content, "image/jpeg")
    assert storage.read_keys == [photo.storage_key]


@pytest.mark.parametrize(
    "lifecycle_status",
    ["draft", "rejected", "approved_unpaid", "expired", "archived"],
)
def test_admin_cannot_retrieve_private_photo_outside_pending_review(
    db_session,
    lifecycle_status,
):
    _, listing = create_listing(db_session, lifecycle_status=lifecycle_status)
    admin_id = uuid4()
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]

    with pytest.raises(ListingPhotoNotFoundError):
        get_listing_photo(
            db_session,
            listing.id,
            photo.id,
            admin_id,
            storage,
            current_user_is_admin=True,
        )

    assert storage.read_keys == []


@pytest.mark.parametrize("current_user_kind", ["anonymous", "non_owner"])
def test_private_listing_photo_is_not_available_to_non_owners(
    db_session,
    current_user_kind,
):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]
    current_user_id = None
    if current_user_kind == "non_owner":
        current_user_id = uuid4()

    with pytest.raises(ListingPhotoNotFoundError):
        get_listing_photo(
            db_session,
            listing.id,
            photo.id,
            current_user_id,
            storage,
        )

    assert storage.read_keys == []


@pytest.mark.parametrize("authenticated", [False, True])
def test_public_available_listing_photo_is_available_to_visitors(
    db_session,
    authenticated,
):
    owner, listing = create_listing(db_session, lifecycle_status="published")
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]
    content = create_image_bytes("PNG")
    storage.saved[photo.storage_key] = content

    result = get_listing_photo(
        db_session,
        listing.id,
        photo.id,
        uuid4() if authenticated else None,
        storage,
    )

    assert result == (content, "image/png")


def test_recently_rented_listing_photo_is_public_within_display_period(
    db_session,
):
    _, listing = create_listing(db_session, lifecycle_status="published")
    listing.availability_status = "rented"
    listing.rented_at = datetime.now(UTC) - timedelta(days=1)
    db_session.commit()
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]
    content = create_image_bytes("WEBP")
    storage.saved[photo.storage_key] = content

    result = get_listing_photo(db_session, listing.id, photo.id, None, storage)

    assert result == (content, "image/webp")


def test_recently_rented_listing_photo_is_private_outside_display_period(
    db_session,
):
    _, listing = create_listing(db_session, lifecycle_status="published")
    listing.availability_status = "rented"
    listing.rented_at = datetime.now(UTC) - timedelta(
        days=settings.RECENTLY_RENTED_DISPLAY_DAYS + 1
    )
    db_session.commit()
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]

    with pytest.raises(ListingPhotoNotFoundError):
        get_listing_photo(db_session, listing.id, photo.id, None, storage)

    assert storage.read_keys == []


@pytest.mark.parametrize("visibility_blocker", ["expired", "active_hold"])
def test_expired_or_held_listing_photo_is_private(
    db_session,
    visibility_blocker,
):
    _, listing = create_listing(db_session, lifecycle_status="published")
    now = datetime.now(UTC)
    if visibility_blocker == "expired":
        listing.expires_at = now - timedelta(seconds=1)
    else:
        listing.hold_expires_at = now + timedelta(minutes=5)
    db_session.commit()
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]

    with pytest.raises(ListingPhotoNotFoundError):
        get_listing_photo(db_session, listing.id, photo.id, None, storage)

    assert storage.read_keys == []


@pytest.mark.parametrize(
    "inactive_record",
    ["owner", "category", "property_type", "town", "neighborhood", "area"],
)
def test_inactive_related_records_prevent_public_photo_access(
    db_session,
    inactive_record,
):
    owner, listing = create_listing(db_session, lifecycle_status="published")
    property_type = db_session.get(PropertyType, listing.property_type_id)
    area = db_session.get(Area, listing.area_id)
    neighborhood = db_session.get(Neighborhood, area.neighborhood_id)
    town = db_session.get(Town, neighborhood.town_id)
    category = db_session.get(PropertyCategory, property_type.category_id)
    records = {
        "owner": owner,
        "category": category,
        "property_type": property_type,
        "town": town,
        "neighborhood": neighborhood,
        "area": area,
    }
    records[inactive_record].is_active = False
    db_session.commit()
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]

    with pytest.raises(ListingPhotoNotFoundError):
        get_listing_photo(db_session, listing.id, photo.id, None, storage)

    assert storage.read_keys == []


def test_unknown_listing_photo_is_not_found(db_session):
    _, listing = create_listing(db_session)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]

    with pytest.raises(ListingPhotoNotFoundError):
        get_listing_photo(db_session, uuid4(), photo.id, None, storage)

    assert storage.read_keys == []


def test_unknown_photo_is_not_found(db_session):
    _, listing = create_listing(db_session)
    storage = FakeStorage()

    with pytest.raises(ListingPhotoNotFoundError):
        get_listing_photo(db_session, listing.id, uuid4(), None, storage)

    assert storage.read_keys == []


def test_photo_from_another_listing_is_not_found(db_session):
    owner, listing = create_listing(db_session)
    other_listing = Listing(
        owner_id=owner.id,
        property_type_id=listing.property_type_id,
        area_id=listing.area_id,
        rent_amount=Decimal("1000.00"),
        description="Another listing.",
        lifecycle_status="draft",
        availability_status="available",
    )
    db_session.add(other_listing)
    db_session.commit()
    storage = FakeStorage()
    photo = add_listing_photos(db_session, other_listing, storage, count=1)[0]

    with pytest.raises(ListingPhotoNotFoundError):
        get_listing_photo(db_session, listing.id, photo.id, owner.id, storage)

    assert storage.read_keys == []


def test_missing_storage_object_is_not_found_without_exposing_key(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]
    storage.saved.pop(photo.storage_key)

    with pytest.raises(ListingPhotoNotFoundError) as exc_info:
        get_listing_photo(db_session, listing.id, photo.id, owner.id, storage)

    assert str(exc_info.value) == ""
    assert exc_info.value.__suppress_context__


def test_unexpected_storage_error_is_propagated(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]
    storage_error = RuntimeError("storage unavailable")
    storage.read_error = storage_error

    with pytest.raises(RuntimeError) as exc_info:
        get_listing_photo(db_session, listing.id, photo.id, owner.id, storage)

    assert exc_info.value is storage_error


@pytest.mark.parametrize(
    ("image_format", "media_type"),
    [
        ("JPEG", "image/jpeg"),
        ("PNG", "image/png"),
        ("WEBP", "image/webp"),
    ],
)
def test_listing_photo_media_type_is_detected_from_image_content(
    db_session,
    image_format,
    media_type,
):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]
    content = create_image_bytes(image_format)
    storage.saved[photo.storage_key] = content

    result = get_listing_photo(db_session, listing.id, photo.id, owner.id, storage)

    assert result == (content, media_type)


def test_malformed_stored_photo_is_rejected(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]
    storage.saved[photo.storage_key] = b"not an image"

    with pytest.raises(InvalidPhotoError):
        get_listing_photo(db_session, listing.id, photo.id, owner.id, storage)


def test_truncated_stored_photo_is_rejected(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]
    storage.saved[photo.storage_key] = create_image_bytes("JPEG")[:-20]

    with pytest.raises(InvalidPhotoError):
        get_listing_photo(db_session, listing.id, photo.id, owner.id, storage)


def test_unsupported_stored_photo_format_is_rejected(db_session):
    owner, listing = create_listing(db_session)
    storage = FakeStorage()
    photo = add_listing_photos(db_session, listing, storage, count=1)[0]
    storage.saved[photo.storage_key] = create_image_bytes("GIF")

    with pytest.raises(UnsupportedPhotoFormatError):
        get_listing_photo(db_session, listing.id, photo.id, owner.id, storage)
