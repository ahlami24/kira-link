from pathlib import Path, PureWindowsPath

from azure.core.exceptions import ResourceNotFoundError
from azure.storage.blob import BlobServiceClient


class AzureBlobStorage:
    """Store uploaded files in an Azure Blob Storage container."""

    def __init__(self, connection_string: str, container_name: str) -> None:
        self._service_client = BlobServiceClient.from_connection_string(
            connection_string
        )
        self._container_client = self._service_client.get_container_client(
            container_name
        )

    @staticmethod
    def _validate_key(key: str) -> None:
        windows_key = PureWindowsPath(key)
        if (
            not key
            or Path(key).is_absolute()
            or windows_key.drive
            or windows_key.root
            or ".." in key.replace("\\", "/").split("/")
        ):
            raise ValueError("Invalid storage key.")

    def save(self, key: str, content: bytes) -> None:
        self._validate_key(key)
        blob_client = self._container_client.get_blob_client(key)
        blob_client.upload_blob(content, overwrite=True)

    def read(self, key: str) -> bytes:
        self._validate_key(key)
        blob_client = self._container_client.get_blob_client(key)

        try:
            return blob_client.download_blob().readall()
        except ResourceNotFoundError as exc:
            if getattr(exc, "error_code", None) != "BlobNotFound":
                raise
            raise FileNotFoundError(key) from exc

    def delete(self, key: str) -> None:
        self._validate_key(key)
        blob_client = self._container_client.get_blob_client(key)

        try:
            blob_client.delete_blob()
        except ResourceNotFoundError as exc:
            if getattr(exc, "error_code", None) != "BlobNotFound":
                raise
