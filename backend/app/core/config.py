from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    DATABASE_URL: str

    JWT_SECRET_KEY: SecretStr
    JWT_ALGORITHM: Literal["HS256"] = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    RECENTLY_RENTED_DISPLAY_DAYS: int = Field(
        default=30,
        gt=0,
    )
    # File storage
    STORAGE_PROVIDER: Literal["local", "azure"] = "local"
    LOCAL_STORAGE_PATH: Path = PROJECT_ROOT / "uploads"

    AZURE_STORAGE_CONNECTION_STRING: SecretStr | None = None
    AZURE_STORAGE_CONTAINER: str = "listing-photos"

    # Photo upload limits
    MAX_PHOTO_SIZE_BYTES: int = Field(
        default=5 * 1024 * 1024,
        gt=0,
    )
    MAX_PHOTOS_PER_LISTING: int = Field(
        default=10,
        gt=0,
    )

    @field_validator("JWT_SECRET_KEY")
    @classmethod
    def validate_jwt_secret(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("JWT_SECRET_KEY must be at least 32 characters long.")
        return value

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
