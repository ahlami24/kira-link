from unittest.mock import Mock

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.core.dependencies import get_storage_backend
from app.shared.storage.azure import AzureBlobStorage
from app.shared.storage.factory import create_storage_backend
from app.shared.storage.local import LocalStorage


def make_settings(**overrides):
    values = {
        "DATABASE_URL": "postgresql+psycopg://test:test@localhost/test",
        "JWT_SECRET_KEY": SecretStr("x" * 32),
    }
    values.update(overrides)
    return Settings(**values)


def test_local_provider_returns_local_storage(tmp_path):
    settings = make_settings(
        STORAGE_PROVIDER="local",
        LOCAL_STORAGE_PATH=tmp_path / "uploads",
    )

    backend = create_storage_backend(settings)

    assert isinstance(backend, LocalStorage)


def test_local_provider_uses_configured_path(tmp_path):
    storage_path = tmp_path / "custom-uploads"
    settings = make_settings(
        STORAGE_PROVIDER="local",
        LOCAL_STORAGE_PATH=storage_path,
    )

    backend = create_storage_backend(settings)

    assert isinstance(backend, LocalStorage)
    assert backend.storage_path == storage_path


def test_azure_provider_uses_configured_credentials_and_container(monkeypatch):
    connection_string = "test-connection-string"
    container_name = "photos"
    settings = make_settings(
        STORAGE_PROVIDER="azure",
        AZURE_STORAGE_CONNECTION_STRING=connection_string,
        AZURE_STORAGE_CONTAINER=container_name,
    )
    service_client = Mock()
    from_connection_string = Mock(return_value=service_client)
    monkeypatch.setattr(
        "app.shared.storage.azure.BlobServiceClient.from_connection_string",
        from_connection_string,
    )

    backend = create_storage_backend(settings)

    assert isinstance(backend, AzureBlobStorage)
    from_connection_string.assert_called_once_with(connection_string)
    service_client.get_container_client.assert_called_once_with(container_name)
    service_client.get_container_client.return_value.create_container.assert_not_called()


def test_factory_rejects_missing_azure_connection_string():
    settings = make_settings()
    settings.STORAGE_PROVIDER = "azure"

    with pytest.raises(ValueError, match="AZURE_STORAGE_CONNECTION_STRING is required"):
        create_storage_backend(settings)


def test_settings_reject_azure_without_connection_string():
    with pytest.raises(ValidationError) as exc_info:
        make_settings(STORAGE_PROVIDER="azure")

    assert "AZURE_STORAGE_CONNECTION_STRING is required" in str(exc_info.value)


def test_settings_reject_unsupported_storage_provider():
    with pytest.raises(ValidationError):
        make_settings(STORAGE_PROVIDER="unsupported")


def test_get_storage_backend_uses_application_settings(monkeypatch):
    settings = make_settings()
    backend = Mock()
    factory = Mock(return_value=backend)
    monkeypatch.setattr("app.core.dependencies.settings", settings)
    monkeypatch.setattr("app.core.dependencies.create_storage_backend", factory)

    result = get_storage_backend()

    assert result is backend
    factory.assert_called_once_with(settings)
