from pathlib import Path, PureWindowsPath


class LocalStorage:
    """Store uploaded files on the local filesystem."""

    def __init__(self, storage_path: Path) -> None:
        self.storage_path = storage_path.resolve()
        self.storage_path.mkdir(parents=True, exist_ok=True)

    def _get_file_path(self, key: str) -> Path:
        windows_key = PureWindowsPath(key)
        if (
            not key
            or Path(key).is_absolute()
            or windows_key.drive
            or windows_key.root
            or ".." in key.replace("\\", "/").split("/")
        ):
            raise ValueError("Invalid storage key.")

        file_path = (self.storage_path / key).resolve()

        if (
            not file_path.is_relative_to(self.storage_path)
            or file_path == self.storage_path
            or file_path.is_dir()
        ):
            raise ValueError("Invalid storage key.")

        return file_path

    def save(self, key: str, content: bytes) -> None:
        file_path = self._get_file_path(key)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_bytes(content)

    def read(self, key: str) -> bytes:
        file_path = self._get_file_path(key)
        return file_path.read_bytes()

    def delete(self, key: str) -> None:
        file_path = self._get_file_path(key)

        if file_path.exists():
            file_path.unlink()
