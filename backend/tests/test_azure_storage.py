from unittest.mock import Mock

import pytest
from azure.core.exceptions import ResourceNotFoundError, ServiceRequestError

from app.shared.storage.azure import AzureBlobStorage


@pytest.fixture
def azure_storage(monkeypatch):
    blob_client = Mock()
    container_client = Mock()
    container_client.get_blob_client.return_value = blob_client
    service_client = Mock()
    service_client.get_container_client.return_value = container_client
    from_connection_string = Mock(return_value=service_client)
    monkeypatch.setattr(
        "app.shared.storage.azure.BlobServiceClient.from_connection_string",
        from_connection_string,
    )

    storage = AzureBlobStorage("connection-string", "listing-photos")
    return (
        storage,
        from_connection_string,
        service_client,
        container_client,
        blob_client,
    )


def test_initializes_azure_clients_without_creating_container(azure_storage):
    _, from_connection_string, service_client, container_client, _ = azure_storage

    from_connection_string.assert_called_once_with("connection-string")
    service_client.get_container_client.assert_called_once_with("listing-photos")
    container_client.create_container.assert_not_called()


def test_uploads_blob_with_overwrite_enabled(azure_storage):
    storage, _, _, container_client, blob_client = azure_storage
    content = b"photo content"

    storage.save("photo.jpg", content)

    container_client.get_blob_client.assert_called_once_with("photo.jpg")
    blob_client.upload_blob.assert_called_once_with(content, overwrite=True)


def test_preserves_nested_storage_key(azure_storage):
    storage, _, _, container_client, blob_client = azure_storage

    storage.save("listing-123/photo-1.jpg", b"photo")

    container_client.get_blob_client.assert_called_once_with("listing-123/photo-1.jpg")
    blob_client.upload_blob.assert_called_once_with(b"photo", overwrite=True)


def test_reads_blob_bytes(azure_storage):
    storage, _, _, container_client, blob_client = azure_storage
    content = b"exact downloaded image bytes\x00\xff"
    blob_client.download_blob.return_value.readall.return_value = content

    result = storage.read("listing-123/photo-1.jpg")

    assert result == content
    container_client.get_blob_client.assert_called_once_with("listing-123/photo-1.jpg")
    blob_client.download_blob.assert_called_once_with()
    blob_client.download_blob.return_value.readall.assert_called_once_with()


def test_reading_missing_blob_raises_file_not_found(azure_storage):
    storage, _, _, _, blob_client = azure_storage
    error = ResourceNotFoundError(message="Blob not found")
    error.error_code = "BlobNotFound"
    blob_client.download_blob.side_effect = error

    with pytest.raises(FileNotFoundError) as exc_info:
        storage.read("missing.jpg")

    assert exc_info.value.args == ("missing.jpg",)


def test_reading_missing_container_error_is_propagated(azure_storage):
    storage, _, _, _, blob_client = azure_storage
    error = ResourceNotFoundError(message="Container not found")
    error.error_code = "ContainerNotFound"
    blob_client.download_blob.side_effect = error

    with pytest.raises(ResourceNotFoundError) as exc_info:
        storage.read("photo.jpg")

    assert exc_info.value is error


def test_reading_resource_not_found_without_error_code_is_propagated(azure_storage):
    storage, _, _, _, blob_client = azure_storage
    error = ResourceNotFoundError(message="Resource not found")
    blob_client.download_blob.side_effect = error

    with pytest.raises(ResourceNotFoundError) as exc_info:
        storage.read("photo.jpg")

    assert exc_info.value is error


def test_reading_other_azure_error_is_propagated(azure_storage):
    storage, _, _, _, blob_client = azure_storage
    error = ServiceRequestError("Request failed")
    blob_client.download_blob.side_effect = error

    with pytest.raises(ServiceRequestError) as exc_info:
        storage.read("photo.jpg")

    assert exc_info.value is error


def test_deletes_blob(azure_storage):
    storage, _, _, container_client, blob_client = azure_storage

    storage.delete("photo.jpg")

    container_client.get_blob_client.assert_called_once_with("photo.jpg")
    blob_client.delete_blob.assert_called_once_with()


def test_deleting_missing_blob_is_a_no_op(azure_storage):
    storage, _, _, _, blob_client = azure_storage
    error = ResourceNotFoundError(message="Blob not found")
    error.error_code = "BlobNotFound"
    blob_client.delete_blob.side_effect = error

    storage.delete("missing.jpg")

    blob_client.delete_blob.assert_called_once_with()


def test_missing_container_error_is_propagated(azure_storage):
    storage, _, _, _, blob_client = azure_storage
    error = ResourceNotFoundError(message="Container not found")
    error.error_code = "ContainerNotFound"
    blob_client.delete_blob.side_effect = error

    with pytest.raises(ResourceNotFoundError) as exc_info:
        storage.delete("photo.jpg")

    assert exc_info.value is error


def test_resource_not_found_without_error_code_is_propagated(azure_storage):
    storage, _, _, _, blob_client = azure_storage
    error = ResourceNotFoundError(message="Resource not found")
    blob_client.delete_blob.side_effect = error

    with pytest.raises(ResourceNotFoundError) as exc_info:
        storage.delete("photo.jpg")

    assert exc_info.value is error


def test_other_azure_errors_are_propagated(azure_storage):
    storage, _, _, _, blob_client = azure_storage
    error = ServiceRequestError("Request failed")
    blob_client.delete_blob.side_effect = error

    with pytest.raises(ServiceRequestError) as exc_info:
        storage.delete("photo.jpg")

    assert exc_info.value is error


@pytest.mark.parametrize(
    ("key", "operation"),
    [
        ("", "save"),
        ("", "delete"),
        ("", "read"),
        ("/tmp/photo.jpg", "save"),
        ("/tmp/photo.jpg", "delete"),
        ("/tmp/photo.jpg", "read"),
        (r"C:\photo.jpg", "save"),
        (r"C:\photo.jpg", "delete"),
        (r"C:\photo.jpg", "read"),
        (r"\photo.jpg", "save"),
        (r"\photo.jpg", "delete"),
        (r"\photo.jpg", "read"),
        ("../photo.jpg", "save"),
        ("../photo.jpg", "delete"),
        ("../photo.jpg", "read"),
        ("nested/../photo.jpg", "save"),
        ("nested/../photo.jpg", "delete"),
        ("nested/../photo.jpg", "read"),
        (r"nested\..\photo.jpg", "save"),
        (r"nested\..\photo.jpg", "delete"),
        (r"nested\..\photo.jpg", "read"),
    ],
)
def test_rejects_invalid_keys(azure_storage, key, operation):
    storage, _, _, container_client, _ = azure_storage

    with pytest.raises(ValueError, match="Invalid storage key"):
        if operation == "save":
            storage.save(key, b"unsafe")
        elif operation == "read":
            storage.read(key)
        else:
            storage.delete(key)

    container_client.get_blob_client.assert_not_called()
