import pytest

from app.modules.listings.models import ListingPhotoConfig, ListingPhotoConfigAudit
from app.modules.listings.service import (
    ListingPhotoConfigMinimumError,
    ListingPhotoConfigNoChangesError,
    ListingPhotoConfigNotFoundError,
    get_listing_photo_config,
    update_listing_photo_config,
)
from app.modules.users.models import User


def create_admin(db_session):
    admin = User(
        full_name="Photo Config Admin",
        phone_number="+251900000071",
        password_hash="test-hash",
        is_admin=True,
    )
    db_session.add(admin)
    db_session.flush()
    return admin


def test_get_listing_photo_config(db_session):
    config = get_listing_photo_config(db_session)

    assert config.id == 1
    assert config.max_photos == 5
    assert config.updated_by is None


def test_get_listing_photo_config_when_missing(db_session):
    db_session.delete(db_session.get(ListingPhotoConfig, 1))
    db_session.commit()

    with pytest.raises(ListingPhotoConfigNotFoundError):
        get_listing_photo_config(db_session)


def test_update_listing_photo_config_and_record_audit(db_session):
    admin = create_admin(db_session)

    config = update_listing_photo_config(
        db_session,
        max_photos=8,
        reason="Increase listing photo allowance",
        admin_id=admin.id,
    )

    assert config.max_photos == 8
    assert config.updated_by == admin.id

    audit = db_session.query(ListingPhotoConfigAudit).one()
    assert audit.max_photos_before == 5
    assert audit.max_photos_after == 8
    assert audit.reason == "Increase listing photo allowance"
    assert audit.changed_by == admin.id
    assert audit.changed_at is not None


def test_update_listing_photo_config_rejects_unchanged_value(db_session):
    admin = create_admin(db_session)

    with pytest.raises(ListingPhotoConfigNoChangesError):
        update_listing_photo_config(
            db_session,
            max_photos=5,
            reason="No actual change",
            admin_id=admin.id,
        )

    assert db_session.query(ListingPhotoConfigAudit).count() == 0


def test_update_listing_photo_config_rejects_value_below_minimum(db_session):
    admin = create_admin(db_session)

    with pytest.raises(ListingPhotoConfigMinimumError):
        update_listing_photo_config(
            db_session,
            max_photos=1,
            reason="Too few photos",
            admin_id=admin.id,
        )

    config = get_listing_photo_config(db_session)
    assert config.max_photos == 5
    assert db_session.query(ListingPhotoConfigAudit).count() == 0


def test_update_listing_photo_config_when_missing(db_session):
    admin = create_admin(db_session)
    db_session.delete(db_session.get(ListingPhotoConfig, 1))
    db_session.commit()

    with pytest.raises(ListingPhotoConfigNotFoundError):
        update_listing_photo_config(
            db_session,
            max_photos=8,
            reason="Update missing configuration",
            admin_id=admin.id,
        )
