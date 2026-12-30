from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_storage_backend
from app.main import app
from app.modules.catalogue.models import PropertyCategory, PropertyType
from app.modules.listings.models import (
    Listing,
    ListingPhoto,
    ListingPhotoConfig,
)
from app.modules.listings.photo_validation import (
    PhotoTooLargeError,
    read_validated_photo,
)
from app.modules.locations.models import Area, Neighborhood, Town
from app.modules.users.models import User
from tests.admin_mfa import verify_admin_sessions


class FakeStorage:
    def __init__(self):
        self.saved = {}
        self.deleted = []
        self.read_error = None

    def save(self, key, content):
        self.saved[key] = content

    def delete(self, key):
        self.deleted.append(key)
        self.saved.pop(key, None)

    def read(self, key):
        if self.read_error is not None:
            raise self.read_error
        try:
            return self.saved[key]
        except KeyError:
            raise FileNotFoundError(key) from None


@pytest.fixture
def photo_storage():
    return FakeStorage()


@pytest.fixture
def client(db_session, photo_storage):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_storage_backend] = lambda: photo_storage

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


def register_and_login(
    client,
    db_session,
    phone_number="0912345678",
    full_name="Photo Owner",
):
    registration = client.post(
        "/auth/register",
        json={
            "full_name": full_name,
            "phone_number": phone_number,
            "password": "SecurePass123!",
        },
    )
    assert registration.status_code == 201

    login = client.post(
        "/auth/login",
        json={
            "phone_number": phone_number,
            "password": "SecurePass123!",
        },
    )
    assert login.status_code == 200

    user = db_session.scalar(select(User).where(User.full_name == full_name))
    return user, {"Authorization": f"Bearer {login.json()['access_token']}"}


def create_listing(db_session, owner, lifecycle_status="draft"):
    category = PropertyCategory(slug="residential", is_active=True)
    town = Town(slug="test-town", is_active=True)
    db_session.add_all([category, town])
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
    return listing


def add_photo(db_session, listing, storage, position=0):
    photo = ListingPhoto(
        listing_id=listing.id,
        storage_key=f"listings/{listing.id}/photo-{position}",
        position=position,
    )
    db_session.add(photo)
    db_session.commit()
    storage.saved[photo.storage_key] = b"photo"
    return photo


def make_image(image_format):
    image = Image.new("RGB", (2, 2), color=(200, 100, 50))
    contents = BytesIO()
    image.save(contents, format=image_format)
    return contents.getvalue()


def test_sanitized_photo_size_limit_is_enforced(monkeypatch):
    content = make_image("JPEG")
    max_size_bytes = len(content)
    monkeypatch.setattr(
        "app.modules.listings.photo_validation._sanitize_photo",
        lambda _content, _image_format: b"x" * (max_size_bytes + 1),
    )

    with pytest.raises(
        PhotoTooLargeError,
        match="Uploaded photo exceeds the size limit.",
    ):
        read_validated_photo(BytesIO(content), max_size_bytes)


def make_image_with_exif(image_format, orientation=1):
    image = Image.new("RGB", (3, 2))
    image.putdata(
        [
            (255, 0, 0),
            (0, 255, 0),
            (0, 0, 255),
            (255, 255, 0),
            (0, 255, 255),
            (255, 0, 255),
        ]
    )
    exif = Image.Exif()
    exif[274] = orientation
    exif[34853] = {
        1: "N",
        2: (40.0, 0.0, 0.0),
        3: "W",
        4: (74.0, 0.0, 0.0),
    }

    contents = BytesIO()
    image.save(contents, format=image_format, exif=exif)
    return contents.getvalue()


def upload_photo(client, listing_id, headers, content, filename="upload.jpg"):
    return client.post(
        f"/listings/{listing_id}/photos",
        headers=headers,
        files={"file": (filename, content, "image/jpeg")},
    )


def replace_photo(
    client,
    listing_id,
    photo_id,
    headers,
    content,
    filename="replace.jpg",
):
    return client.put(
        f"/listings/{listing_id}/photos/{photo_id}",
        headers=headers,
        files={"file": (filename, content, "image/jpeg")},
    )


def reorder_photos(client, listing_id, headers, photo_ids):
    return client.patch(
        f"/listings/{listing_id}/photos/reorder",
        headers=headers,
        json={"photo_ids": [str(photo_id) for photo_id in photo_ids]},
    )


def delete_photo(client, listing_id, photo_id, headers):
    return client.delete(
        f"/listings/{listing_id}/photos/{photo_id}",
        headers=headers,
    )


def retrieve_photo(client, listing_id, photo_id, headers=None):
    return client.get(
        f"/listings/{listing_id}/photos/{photo_id}/file",
        headers=headers,
    )


def test_upload_returns_metadata_and_persists_photo(
    client,
    db_session,
    photo_storage,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)

    response = upload_photo(
        client,
        listing.id,
        headers,
        make_image("JPEG"),
        filename="client-name-not-used.jpg",
    )

    assert response.status_code == 201
    response_data = response.json()
    assert response_data["listing_id"] == str(listing.id)
    assert response_data["position"] == 0
    assert "id" in response_data
    assert "created_at" in response_data
    assert "storage_key" not in response_data

    photo = db_session.get(ListingPhoto, UUID(response_data["id"]))
    assert photo is not None
    assert photo.storage_key in photo_storage.saved
    assert "client-name-not-used.jpg" not in photo.storage_key


@pytest.mark.parametrize("image_format", ["JPEG", "PNG", "WEBP"])
def test_upload_removes_exif_gps_metadata_from_supported_formats(
    client,
    db_session,
    photo_storage,
    image_format,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    content = make_image_with_exif(image_format)

    with Image.open(BytesIO(content)) as original:
        assert original.getexif().get_ifd(34853)

    response = upload_photo(client, listing.id, headers, content)

    assert response.status_code == 201
    photo = db_session.get(ListingPhoto, UUID(response.json()["id"]))
    assert photo is not None
    sanitized_content = photo_storage.saved[photo.storage_key]
    with Image.open(BytesIO(sanitized_content)) as sanitized:
        assert sanitized.format == image_format
        sanitized.load()
        assert not sanitized.getexif()


def test_upload_applies_exif_orientation_before_removing_metadata(
    client,
    db_session,
    photo_storage,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    content = make_image_with_exif("PNG", orientation=6)

    response = upload_photo(client, listing.id, headers, content)

    assert response.status_code == 201
    photo = db_session.get(ListingPhoto, UUID(response.json()["id"]))
    assert photo is not None
    with Image.open(BytesIO(photo_storage.saved[photo.storage_key])) as sanitized:
        assert sanitized.format == "PNG"
        assert sanitized.size == (2, 3)
        assert list(sanitized.get_flattened_data()) == [
            (255, 255, 0),
            (255, 0, 0),
            (0, 255, 255),
            (0, 255, 0),
            (255, 0, 255),
            (0, 0, 255),
        ]
        assert not sanitized.getexif()


def test_upload_requires_authentication(client, db_session, photo_storage):
    owner, _ = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)

    response = upload_photo(client, listing.id, None, make_image("JPEG"))

    assert response.status_code == 401
    assert photo_storage.saved == {}


def test_upload_unknown_listing_returns_404(client, db_session, photo_storage):
    _, headers = register_and_login(client, db_session)

    response = upload_photo(client, uuid4(), headers, make_image("JPEG"))

    assert response.status_code == 404
    assert photo_storage.saved == {}


def test_upload_to_another_users_listing_returns_404(
    client,
    db_session,
    photo_storage,
):
    owner, _ = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    administrator, admin_headers = register_and_login(
        client,
        db_session,
        phone_number="0912345679",
        full_name="Other Admin",
    )
    administrator.is_admin = True
    db_session.commit()

    response = upload_photo(client, listing.id, admin_headers, make_image("JPEG"))

    assert response.status_code == 404
    assert photo_storage.saved == {}


@pytest.mark.parametrize("lifecycle_status", ["draft", "rejected"])
def test_upload_is_allowed_for_editable_lifecycle_statuses(
    client,
    db_session,
    lifecycle_status,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner, lifecycle_status)

    response = upload_photo(client, listing.id, headers, make_image("JPEG"))

    assert response.status_code == 201


@pytest.mark.parametrize(
    "lifecycle_status",
    ["pending_review", "approved_unpaid", "published", "expired", "archived"],
)
def test_upload_is_rejected_for_non_editable_lifecycle_statuses(
    client,
    db_session,
    photo_storage,
    lifecycle_status,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner, lifecycle_status)

    response = upload_photo(client, listing.id, headers, make_image("JPEG"))

    assert response.status_code == 409
    assert photo_storage.saved == {}


@pytest.mark.parametrize("image_format", ["JPEG", "PNG", "WEBP"])
def test_upload_accepts_supported_image_formats(
    client,
    db_session,
    image_format,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)

    response = upload_photo(
        client,
        listing.id,
        headers,
        make_image(image_format),
        filename="untrusted-extension.txt",
    )

    assert response.status_code == 201


def test_upload_rejects_invalid_image_content(client, db_session):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)

    response = upload_photo(client, listing.id, headers, b"not an image")

    assert response.status_code == 422


def test_upload_rejects_truncated_image(client, db_session):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    truncated_image = make_image("JPEG")[:20]

    response = upload_photo(client, listing.id, headers, truncated_image)

    assert response.status_code == 422


@pytest.mark.parametrize("image_format", ["GIF", "TIFF", "BMP"])
def test_upload_rejects_unsupported_image_formats(
    client,
    db_session,
    image_format,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)

    response = upload_photo(
        client,
        listing.id,
        headers,
        make_image(image_format),
        filename=f"photo.{image_format.lower()}",
    )

    assert response.status_code == 415


def test_spoofed_mime_type_does_not_allow_invalid_image(client, db_session):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)

    response = upload_photo(
        client,
        listing.id,
        headers,
        b"<svg></svg>",
        filename="photo.jpg",
    )

    assert response.status_code == 422


def test_upload_rejects_oversized_image(
    client,
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(settings, "MAX_PHOTO_SIZE_BYTES", 64)
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)

    response = upload_photo(client, listing.id, headers, b"x" * 65)

    assert response.status_code == 413


def test_upload_enforces_photo_limit_and_sequential_positions(
    client,
    db_session,
    photo_storage,
):
    config = db_session.get(ListingPhotoConfig, 1)
    config.max_photos = 2
    db_session.commit()
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    image = make_image("PNG")

    responses = [upload_photo(client, listing.id, headers, image) for _ in range(2)]
    rejected_response = upload_photo(client, listing.id, headers, image)

    assert [response.status_code for response in responses] == [201, 201]
    assert [response.json()["position"] for response in responses] == [0, 1]
    assert rejected_response.status_code == 409
    assert len(photo_storage.saved) == 2


def test_delete_photo_returns_204_and_removes_photo(
    client,
    db_session,
    photo_storage,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photo = add_photo(db_session, listing, photo_storage)

    response = delete_photo(client, listing.id, photo.id, headers)

    assert response.status_code == 204
    assert response.content == b""
    assert db_session.get(ListingPhoto, photo.id) is None
    assert photo.storage_key not in photo_storage.saved


def test_delete_photo_requires_authentication(
    client,
    db_session,
    photo_storage,
):
    owner, _ = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photo = add_photo(db_session, listing, photo_storage)

    response = delete_photo(client, listing.id, photo.id, None)

    assert response.status_code == 401
    assert db_session.get(ListingPhoto, photo.id) is not None
    assert photo.storage_key in photo_storage.saved


def test_delete_unknown_listing_returns_404(client, db_session, photo_storage):
    _, headers = register_and_login(client, db_session)

    response = delete_photo(client, uuid4(), uuid4(), headers)

    assert response.status_code == 404
    assert photo_storage.deleted == []


def test_delete_another_users_photo_returns_404(
    client,
    db_session,
    photo_storage,
):
    owner, _ = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photo = add_photo(db_session, listing, photo_storage)
    _, other_headers = register_and_login(
        client,
        db_session,
        phone_number="0912345679",
        full_name="Other User",
    )

    response = delete_photo(client, listing.id, photo.id, other_headers)

    assert response.status_code == 404
    assert db_session.get(ListingPhoto, photo.id) is not None
    assert photo.storage_key in photo_storage.saved


def test_delete_unknown_photo_returns_404(client, db_session, photo_storage):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)

    response = delete_photo(client, listing.id, uuid4(), headers)

    assert response.status_code == 404
    assert photo_storage.deleted == []


@pytest.mark.parametrize("lifecycle_status", ["pending_review", "published"])
def test_delete_photo_in_disallowed_listing_status_returns_409(
    client,
    db_session,
    photo_storage,
    lifecycle_status,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner, lifecycle_status=lifecycle_status)
    photo = add_photo(db_session, listing, photo_storage)

    response = delete_photo(client, listing.id, photo.id, headers)

    assert response.status_code == 409
    assert db_session.get(ListingPhoto, photo.id) is not None
    assert photo.storage_key in photo_storage.saved


@pytest.mark.parametrize(
    ("image_format", "media_type"),
    [
        ("JPEG", "image/jpeg"),
        ("PNG", "image/png"),
        ("WEBP", "image/webp"),
    ],
)
def test_owner_can_retrieve_private_photo_with_detected_media_type(
    client,
    db_session,
    photo_storage,
    image_format,
    media_type,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photo = add_photo(db_session, listing, photo_storage)
    content = make_image(image_format)
    photo_storage.saved[photo.storage_key] = content

    response = retrieve_photo(client, listing.id, photo.id, headers)

    assert response.status_code == 200
    assert response.headers["content-type"] == media_type
    assert response.content == content
    assert photo.storage_key.encode() not in response.content
    assert all(photo.storage_key not in value for value in response.headers.values())
    assert b"/tmp/" not in response.content


def test_admin_can_retrieve_pending_review_photo(
    client,
    db_session,
    photo_storage,
):
    owner, _ = register_and_login(client, db_session)
    listing = create_listing(
        db_session,
        owner,
        lifecycle_status="pending_review",
    )
    admin, headers = register_and_login(
        client,
        db_session,
        phone_number="0912345679",
        full_name="Photo Admin",
    )
    admin.is_admin = True
    db_session.commit()
    verify_admin_sessions(db_session, admin)
    photo = add_photo(db_session, listing, photo_storage)
    content = make_image("JPEG")
    photo_storage.saved[photo.storage_key] = content

    response = retrieve_photo(client, listing.id, photo.id, headers)

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert response.content == content


def test_anonymous_visitor_can_retrieve_public_available_photo(
    client,
    db_session,
    photo_storage,
):
    owner, _ = register_and_login(client, db_session)
    listing = create_listing(db_session, owner, lifecycle_status="published")
    photo = add_photo(db_session, listing, photo_storage)
    content = make_image("PNG")
    photo_storage.saved[photo.storage_key] = content

    response = retrieve_photo(client, listing.id, photo.id)

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content == content


def test_authenticated_visitor_can_retrieve_public_available_photo(
    client,
    db_session,
    photo_storage,
):
    owner, _ = register_and_login(client, db_session)
    listing = create_listing(db_session, owner, lifecycle_status="published")
    photo = add_photo(db_session, listing, photo_storage)
    content = make_image("WEBP")
    photo_storage.saved[photo.storage_key] = content
    _, visitor_headers = register_and_login(
        client,
        db_session,
        phone_number="0912345679",
        full_name="Photo Visitor",
    )

    response = retrieve_photo(client, listing.id, photo.id, visitor_headers)

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/webp"
    assert response.content == content


def test_anonymous_visitor_can_retrieve_recently_rented_photo(
    client,
    db_session,
    photo_storage,
):
    owner, _ = register_and_login(client, db_session)
    listing = create_listing(db_session, owner, lifecycle_status="published")
    listing.availability_status = "rented"
    listing.rented_at = datetime.now(UTC) - timedelta(days=1)
    db_session.commit()
    photo = add_photo(db_session, listing, photo_storage)
    content = make_image("JPEG")
    photo_storage.saved[photo.storage_key] = content

    response = retrieve_photo(client, listing.id, photo.id)

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert response.content == content


def test_anonymous_visitor_cannot_retrieve_private_photo(
    client,
    db_session,
    photo_storage,
):
    owner, _ = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photo = add_photo(db_session, listing, photo_storage)

    response = retrieve_photo(client, listing.id, photo.id)

    assert response.status_code == 404
    assert response.json() == {"detail": "Listing photo not found."}


def test_non_owner_cannot_retrieve_private_photo(
    client,
    db_session,
    photo_storage,
):
    owner, _ = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photo = add_photo(db_session, listing, photo_storage)
    _, visitor_headers = register_and_login(
        client,
        db_session,
        phone_number="0912345679",
        full_name="Other Photo User",
    )

    response = retrieve_photo(client, listing.id, photo.id, visitor_headers)

    assert response.status_code == 404
    assert response.json() == {"detail": "Listing photo not found."}


def test_invalid_bearer_token_cannot_retrieve_public_photo(
    client,
    db_session,
    photo_storage,
):
    owner, _ = register_and_login(client, db_session)
    listing = create_listing(db_session, owner, lifecycle_status="published")
    photo = add_photo(db_session, listing, photo_storage)

    response = retrieve_photo(
        client,
        listing.id,
        photo.id,
        {"Authorization": "Bearer invalid-token"},
    )

    assert response.status_code == 401


def test_unknown_listing_returns_404_for_photo_request(
    client,
    db_session,
    photo_storage,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photo = add_photo(db_session, listing, photo_storage)

    response = retrieve_photo(client, uuid4(), photo.id, headers)

    assert response.status_code == 404
    assert response.json() == {"detail": "Listing photo not found."}


def test_unknown_photo_returns_404(client, db_session):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)

    response = retrieve_photo(client, listing.id, uuid4(), headers)

    assert response.status_code == 404
    assert response.json() == {"detail": "Listing photo not found."}


def test_photo_from_another_listing_returns_404(
    client,
    db_session,
    photo_storage,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    other_listing = Listing(
        owner_id=owner.id,
        property_type_id=listing.property_type_id,
        area_id=listing.area_id,
        rent_amount=Decimal("1000.00"),
        description="Another photo listing.",
        lifecycle_status="draft",
        availability_status="available",
    )
    db_session.add(other_listing)
    db_session.commit()
    photo = add_photo(db_session, other_listing, photo_storage)

    response = retrieve_photo(client, listing.id, photo.id, headers)

    assert response.status_code == 404
    assert response.json() == {"detail": "Listing photo not found."}


def test_missing_storage_object_returns_404_without_exposing_key(
    client,
    db_session,
    photo_storage,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photo = add_photo(db_session, listing, photo_storage)
    photo_storage.saved.pop(photo.storage_key)

    response = retrieve_photo(client, listing.id, photo.id, headers)

    assert response.status_code == 404
    assert response.json() == {"detail": "Listing photo not found."}
    assert photo.storage_key not in response.text


@pytest.mark.parametrize(
    "content_kind",
    ["malformed", "unsupported"],
)
def test_invalid_stored_photo_returns_generic_500_without_details(
    client,
    db_session,
    photo_storage,
    content_kind,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photo = add_photo(db_session, listing, photo_storage)
    content = b"not an image" if content_kind == "malformed" else make_image("GIF")
    photo_storage.saved[photo.storage_key] = content

    response = retrieve_photo(client, listing.id, photo.id, headers)

    assert response.status_code == 500
    assert response.json() == {"detail": "Stored photo is unavailable."}
    assert photo.storage_key not in response.text
    assert "Only JPEG" not in response.text
    assert "valid image" not in response.text


def test_unexpected_storage_error_is_not_converted_to_not_found(
    client,
    db_session,
    photo_storage,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photo = add_photo(db_session, listing, photo_storage)
    photo_storage.read_error = RuntimeError("storage unavailable")

    with pytest.raises(RuntimeError, match="storage unavailable"):
        retrieve_photo(client, listing.id, photo.id, headers)


def test_replace_photo_returns_existing_metadata_and_updates_storage(
    client,
    db_session,
    photo_storage,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photo = add_photo(db_session, listing, photo_storage, position=2)
    old_storage_key = photo.storage_key
    content = make_image("PNG")

    response = replace_photo(
        client,
        listing.id,
        photo.id,
        headers,
        content,
    )

    assert response.status_code == 200
    response_data = response.json()
    assert response_data["id"] == str(photo.id)
    assert response_data["listing_id"] == str(listing.id)
    assert response_data["position"] == 2
    assert "storage_key" not in response_data
    persisted_photo = db_session.get(ListingPhoto, photo.id)
    assert persisted_photo is not None
    assert persisted_photo.storage_key != old_storage_key
    assert persisted_photo.storage_key in photo_storage.saved
    assert photo_storage.saved[persisted_photo.storage_key] == content
    assert old_storage_key not in photo_storage.saved
    assert photo_storage.deleted == [old_storage_key]


def test_replace_photo_requires_authentication(
    client,
    db_session,
    photo_storage,
):
    owner, _ = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photo = add_photo(db_session, listing, photo_storage)
    old_storage_key = photo.storage_key

    response = replace_photo(
        client,
        listing.id,
        photo.id,
        None,
        make_image("JPEG"),
    )

    assert response.status_code == 401
    assert db_session.get(ListingPhoto, photo.id).storage_key == old_storage_key
    assert photo_storage.deleted == []


def test_non_owner_cannot_replace_photo(
    client,
    db_session,
    photo_storage,
):
    owner, _ = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photo = add_photo(db_session, listing, photo_storage)
    old_storage_key = photo.storage_key
    _, other_headers = register_and_login(
        client,
        db_session,
        phone_number="0912345679",
        full_name="Photo Replacement User",
    )

    response = replace_photo(
        client,
        listing.id,
        photo.id,
        other_headers,
        make_image("JPEG"),
    )

    assert response.status_code == 404
    assert db_session.get(ListingPhoto, photo.id).storage_key == old_storage_key
    assert photo_storage.deleted == []


def test_replace_photo_for_unknown_listing_returns_404(
    client,
    db_session,
    photo_storage,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photo = add_photo(db_session, listing, photo_storage)

    response = replace_photo(
        client,
        uuid4(),
        photo.id,
        headers,
        make_image("JPEG"),
    )

    assert response.status_code == 404
    assert photo_storage.deleted == []


def test_replace_unknown_photo_returns_404(client, db_session, photo_storage):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)

    response = replace_photo(
        client,
        listing.id,
        uuid4(),
        headers,
        make_image("JPEG"),
    )

    assert response.status_code == 404
    assert photo_storage.deleted == []


def test_replace_photo_from_another_listing_returns_404(
    client,
    db_session,
    photo_storage,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    other_listing = Listing(
        owner_id=owner.id,
        property_type_id=listing.property_type_id,
        area_id=listing.area_id,
        rent_amount=Decimal("1000.00"),
        description="Another replacement listing.",
        lifecycle_status="draft",
        availability_status="available",
    )
    db_session.add(other_listing)
    db_session.commit()
    photo = add_photo(db_session, other_listing, photo_storage)
    old_storage_key = photo.storage_key

    response = replace_photo(
        client,
        listing.id,
        photo.id,
        headers,
        make_image("JPEG"),
    )

    assert response.status_code == 404
    assert db_session.get(ListingPhoto, photo.id).storage_key == old_storage_key
    assert photo_storage.deleted == []


@pytest.mark.parametrize(
    "lifecycle_status",
    ["pending_review", "approved_unpaid", "published", "expired", "archived"],
)
def test_replace_photo_rejects_disallowed_listing_lifecycle(
    client,
    db_session,
    photo_storage,
    lifecycle_status,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner, lifecycle_status)
    photo = add_photo(db_session, listing, photo_storage)
    old_storage_key = photo.storage_key

    response = replace_photo(
        client,
        listing.id,
        photo.id,
        headers,
        make_image("JPEG"),
    )

    assert response.status_code == 409
    assert db_session.get(ListingPhoto, photo.id).storage_key == old_storage_key
    assert photo_storage.deleted == []


def test_replace_photo_rejects_oversized_content(
    client,
    db_session,
    monkeypatch,
    photo_storage,
):
    monkeypatch.setattr(settings, "MAX_PHOTO_SIZE_BYTES", 64)
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photo = add_photo(db_session, listing, photo_storage)

    response = replace_photo(
        client,
        listing.id,
        photo.id,
        headers,
        b"x" * 65,
    )

    assert response.status_code == 413
    assert photo_storage.deleted == []


def test_replace_photo_rejects_unsupported_content(
    client,
    db_session,
    photo_storage,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photo = add_photo(db_session, listing, photo_storage)

    response = replace_photo(
        client,
        listing.id,
        photo.id,
        headers,
        make_image("GIF"),
        filename="replacement.gif",
    )

    assert response.status_code == 415
    assert photo_storage.deleted == []


@pytest.mark.parametrize(
    "content_kind",
    ["malformed", "truncated"],
)
def test_replace_photo_rejects_malformed_or_truncated_content(
    client,
    db_session,
    photo_storage,
    content_kind,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photo = add_photo(db_session, listing, photo_storage)
    content = (
        b"not an image" if content_kind == "malformed" else make_image("JPEG")[:20]
    )

    response = replace_photo(
        client,
        listing.id,
        photo.id,
        headers,
        content,
    )

    assert response.status_code == 422
    assert photo_storage.deleted == []


def test_replace_photo_works_at_maximum_photo_count(
    client,
    db_session,
    photo_storage,
):
    config = db_session.get(ListingPhotoConfig, 1)
    config.max_photos = 2
    db_session.commit()
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photos = [
        add_photo(db_session, listing, photo_storage, position=position)
        for position in range(2)
    ]

    response = replace_photo(
        client,
        listing.id,
        photos[1].id,
        headers,
        make_image("JPEG"),
    )

    assert response.status_code == 200
    assert response.json()["id"] == str(photos[1].id)
    assert response.json()["position"] == photos[1].position
    assert "storage_key" not in response.json()
    assert db_session.scalar(select(func.count()).select_from(ListingPhoto)) == 2


def test_reorder_photos_returns_requested_order_without_storage_keys(
    client,
    db_session,
    photo_storage,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photos = [
        add_photo(db_session, listing, photo_storage, position=position)
        for position in range(3)
    ]
    requested_order = [photos[2], photos[0], photos[1]]

    response = reorder_photos(
        client,
        listing.id,
        headers,
        [photo.id for photo in requested_order],
    )

    assert response.status_code == 200
    response_data = response.json()
    assert [photo["id"] for photo in response_data] == [
        str(photo.id) for photo in requested_order
    ]
    assert [photo["position"] for photo in response_data] == [0, 1, 2]
    assert all("storage_key" not in photo for photo in response_data)
    persisted_photos = db_session.scalars(
        select(ListingPhoto)
        .where(ListingPhoto.listing_id == listing.id)
        .order_by(ListingPhoto.position)
    ).all()
    assert [photo.id for photo in persisted_photos] == [
        photo.id for photo in requested_order
    ]


def test_reorder_photos_requires_authentication(
    client,
    db_session,
    photo_storage,
):
    owner, _ = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photos = [
        add_photo(db_session, listing, photo_storage, position=position)
        for position in range(2)
    ]

    response = reorder_photos(
        client,
        listing.id,
        None,
        [photo.id for photo in photos],
    )

    assert response.status_code == 401


def test_reorder_unknown_listing_returns_404(
    client,
    db_session,
    photo_storage,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photos = [
        add_photo(db_session, listing, photo_storage, position=position)
        for position in range(2)
    ]

    response = reorder_photos(
        client,
        uuid4(),
        headers,
        [photo.id for photo in photos],
    )

    assert response.status_code == 404


def test_non_owner_cannot_reorder_photos(
    client,
    db_session,
    photo_storage,
):
    owner, _ = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photos = [
        add_photo(db_session, listing, photo_storage, position=position)
        for position in range(2)
    ]
    _, other_headers = register_and_login(
        client,
        db_session,
        phone_number="0912345679",
        full_name="Photo Reorder User",
    )

    response = reorder_photos(
        client,
        listing.id,
        other_headers,
        [photo.id for photo in photos],
    )

    assert response.status_code == 404


@pytest.mark.parametrize("invalid_order", ["duplicate", "missing", "foreign"])
def test_reorder_rejects_duplicate_missing_and_foreign_photo_ids(
    client,
    db_session,
    photo_storage,
    invalid_order,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photos = [
        add_photo(db_session, listing, photo_storage, position=position)
        for position in range(3)
    ]
    if invalid_order == "duplicate":
        photo_ids = [photos[0].id, photos[0].id, photos[1].id]
    elif invalid_order == "missing":
        photo_ids = [photos[0].id, photos[1].id]
    else:
        other_listing = Listing(
            owner_id=owner.id,
            property_type_id=listing.property_type_id,
            area_id=listing.area_id,
            rent_amount=Decimal("1000.00"),
            description="Foreign photo listing.",
            lifecycle_status="draft",
            availability_status="available",
        )
        db_session.add(other_listing)
        db_session.commit()
        foreign_photo = add_photo(db_session, other_listing, photo_storage)
        photo_ids = [photos[0].id, photos[1].id, foreign_photo.id]

    response = reorder_photos(client, listing.id, headers, photo_ids)

    assert response.status_code == 422


@pytest.mark.parametrize(
    "lifecycle_status",
    ["pending_review", "approved_unpaid", "published", "expired", "archived"],
)
def test_reorder_rejects_disallowed_listing_lifecycle(
    client,
    db_session,
    photo_storage,
    lifecycle_status,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner, lifecycle_status)
    photos = [
        add_photo(db_session, listing, photo_storage, position=position)
        for position in range(2)
    ]

    response = reorder_photos(
        client,
        listing.id,
        headers,
        [photo.id for photo in photos],
    )

    assert response.status_code == 409


@pytest.mark.parametrize("invalid_request", ["empty", "extra_field"])
def test_reorder_request_schema_requires_photo_ids_and_forbids_extra_fields(
    client,
    db_session,
    photo_storage,
    invalid_request,
):
    owner, headers = register_and_login(client, db_session)
    listing = create_listing(db_session, owner)
    photo = add_photo(db_session, listing, photo_storage)
    request_body = (
        {"photo_ids": []}
        if invalid_request == "empty"
        else {"photo_ids": [str(photo.id)], "unexpected": True}
    )

    response = client.patch(
        f"/listings/{listing.id}/photos/reorder",
        headers=headers,
        json=request_body,
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("verified_age", "expected"),
    [(None, 404), (timedelta(hours=13), 404), (timedelta(hours=1), 200)],
    ids=["never-verified", "expired", "verified"],
)
def test_admin_needs_valid_mfa_for_pending_review_photos(
    client, db_session, photo_storage, verified_age, expected
):
    owner, _ = register_and_login(client, db_session)
    listing = create_listing(db_session, owner, lifecycle_status="pending_review")
    admin, headers = register_and_login(
        client, db_session, phone_number="0912345679", full_name="Photo Admin"
    )
    admin.is_admin = True
    db_session.commit()
    if verified_age is not None:
        verify_admin_sessions(
            db_session, admin, verified_at=datetime.now(UTC) - verified_age
        )
    photo = add_photo(db_session, listing, photo_storage)
    photo_storage.saved[photo.storage_key] = make_image("JPEG")

    response = retrieve_photo(client, listing.id, photo.id, headers)

    assert response.status_code == expected


@pytest.mark.parametrize("lifecycle_status", ["draft", "pending_review", "published"])
def test_unverified_admin_keeps_owner_and_public_photo_access(
    client, db_session, photo_storage, lifecycle_status
):
    admin, headers = register_and_login(client, db_session)
    admin.is_admin = True
    db_session.commit()
    listing = create_listing(db_session, admin, lifecycle_status=lifecycle_status)
    photo = add_photo(db_session, listing, photo_storage)
    photo_storage.saved[photo.storage_key] = make_image("JPEG")

    assert retrieve_photo(client, listing.id, photo.id, headers).status_code == 200
    if lifecycle_status == "published":
        assert retrieve_photo(client, listing.id, photo.id).status_code == 200
