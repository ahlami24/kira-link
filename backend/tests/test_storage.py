import pytest

from app.shared.storage.local import LocalStorage


def test_saves_file(tmp_path):
    storage = LocalStorage(tmp_path / "uploads")
    content = b"test image content"

    storage.save("listing-123/photo-1.jpg", content)

    saved_file = tmp_path / "uploads/listing-123/photo-1.jpg"

    assert saved_file.exists()
    assert saved_file.read_bytes() == content


def test_reads_file_bytes(tmp_path):
    storage = LocalStorage(tmp_path / "uploads")
    content = b"exact image bytes\x00\xff"
    storage.save("listing-123/photo-1.jpg", content)

    result = storage.read("listing-123/photo-1.jpg")

    assert result == content


def test_reading_missing_file_raises_file_not_found(tmp_path):
    storage = LocalStorage(tmp_path / "uploads")

    with pytest.raises(FileNotFoundError):
        storage.read("missing/photo.jpg")


def test_creates_nested_directories(tmp_path):
    storage = LocalStorage(tmp_path / "uploads")

    storage.save("a/b/c/photo.jpg", b"image")

    assert (tmp_path / "uploads/a/b/c/photo.jpg").exists()


def test_deletes_file(tmp_path):
    storage = LocalStorage(tmp_path / "uploads")
    storage.save("listing-123/photo.jpg", b"image")

    storage.delete("listing-123/photo.jpg")

    assert not (tmp_path / "uploads/listing-123/photo.jpg").exists()


def test_deleting_missing_file_does_not_fail(tmp_path):
    storage = LocalStorage(tmp_path / "uploads")

    storage.delete("missing/photo.jpg")


@pytest.mark.parametrize(
    ("key", "operation"),
    [
        ("", "save"),
        ("", "delete"),
        ("", "read"),
        ("/tmp/outside.txt", "save"),
        ("/tmp/outside.txt", "delete"),
        ("/tmp/outside.txt", "read"),
        (r"C:\outside.txt", "save"),
        (r"C:\outside.txt", "delete"),
        (r"C:\outside.txt", "read"),
        ("../outside.txt", "save"),
        ("../outside.txt", "delete"),
        ("../outside.txt", "read"),
        ("nested/../../outside.txt", "save"),
        ("nested/../../outside.txt", "delete"),
        ("nested/../../outside.txt", "read"),
    ],
)
def test_rejects_invalid_storage_keys(tmp_path, key, operation):
    storage = LocalStorage(tmp_path / "uploads")

    with pytest.raises(ValueError, match="Invalid storage key"):
        if operation == "save":
            storage.save(key, b"unsafe")
        elif operation == "read":
            storage.read(key)
        else:
            storage.delete(key)


@pytest.mark.parametrize("operation", ["save", "delete", "read"])
def test_rejects_storage_directory_as_file(tmp_path, operation):
    storage_path = tmp_path / "uploads"
    storage_path.mkdir()
    storage = LocalStorage(storage_path)

    with pytest.raises(ValueError, match="Invalid storage key"):
        if operation == "save":
            storage.save(".", b"unsafe")
        elif operation == "read":
            storage.read(".")
        else:
            storage.delete(".")


@pytest.mark.parametrize("operation", ["save", "delete", "read"])
def test_rejects_existing_directory_as_file(tmp_path, operation):
    storage_path = tmp_path / "uploads"
    storage_path.mkdir()
    (storage_path / "existing").mkdir()
    storage = LocalStorage(storage_path)

    with pytest.raises(ValueError, match="Invalid storage key"):
        if operation == "save":
            storage.save("existing", b"unsafe")
        elif operation == "read":
            storage.read("existing")
        else:
            storage.delete("existing")

    assert (storage_path / "existing").is_dir()


@pytest.mark.parametrize("operation", ["save", "delete", "read"])
def test_rejects_symlink_to_outside_storage(tmp_path, operation):
    storage_path = tmp_path / "uploads"
    storage_path.mkdir()
    external_file = tmp_path / "outside.txt"
    external_file.write_bytes(b"original")
    symlink_path = storage_path / "outside-link.txt"
    try:
        symlink_path.symlink_to(external_file)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"Symlink creation is unavailable: {exc}")
    storage = LocalStorage(storage_path)

    with pytest.raises(ValueError, match="Invalid storage key"):
        if operation == "save":
            storage.save("outside-link.txt", b"unsafe")
        elif operation == "read":
            storage.read("outside-link.txt")
        else:
            storage.delete("outside-link.txt")

    assert external_file.read_bytes() == b"original"
