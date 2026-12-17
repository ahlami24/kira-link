from typing import Protocol


class StorageBackend(Protocol):
    """Contract implemented by all file storage providers."""

    def save(self, key: str, content: bytes) -> None:
        """Save file content using the supplied storage key."""
        ...

    def read(self, key: str) -> bytes:
        """Read file content using the supplied storage key."""
        ...

    def delete(self, key: str) -> None:
        """Delete a file using its storage key."""
        ...
