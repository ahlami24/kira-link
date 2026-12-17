import logging
from decimal import Decimal
from unittest.mock import Mock

import pytest
from sqlalchemy import func, select

from app.modules.catalogue.models import PropertyCategory, PropertyType
from app.modules.listings.models import Listing, ListingPhoto
from app.modules.listings.service import upload_listing_photo
from app.modules.locations.models import Area, Neighborhood, Town
from app.modules.users.models import User


class FakeStorage:
    def __init__(self):
        self.saved = {}
        self.deleted = []
        self.save_error = None
        self.save_error_after_write = None
        self.delete_error = None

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
        monthly_rent=Decimal("1000.00"),
        description="Photo upload test listing.",
        lifecycle_status=lifecycle_status,
        availability_status="available",
    )
    db_session.add(listing)
    db_session.commit()

    return owner, listing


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
