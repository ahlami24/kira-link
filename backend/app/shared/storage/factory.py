from app.core.config import Settings
from app.shared.storage.azure import AzureBlobStorage
from app.shared.storage.base import StorageBackend
from app.shared.storage.local import LocalStorage


def create_storage_backend(settings: Settings) -> StorageBackend:
    if settings.STORAGE_PROVIDER == "local":
        return LocalStorage(settings.LOCAL_STORAGE_PATH)

    if settings.STORAGE_PROVIDER == "azure":
        connection_string = settings.AZURE_STORAGE_CONNECTION_STRING
        if connection_string is None or not connection_string.get_secret_value():
            raise ValueError(
                "AZURE_STORAGE_CONNECTION_STRING is required when "
                "STORAGE_PROVIDER is 'azure'."
            )
        return AzureBlobStorage(
            connection_string.get_secret_value(),
            settings.AZURE_STORAGE_CONTAINER,
        )

    raise ValueError(f"Unsupported storage provider: {settings.STORAGE_PROVIDER!r}.")
