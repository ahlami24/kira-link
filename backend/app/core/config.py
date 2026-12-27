from pathlib import Path
from typing import Literal, Self

from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    DATABASE_URL: str

    JWT_SECRET_KEY: SecretStr
    TOTP_ENCRYPTION_KEY: SecretStr | None = None
    JWT_ALGORITHM: Literal["HS256"] = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=30, gt=0)
    AUTH_SESSION_EXPIRE_DAYS: int = Field(default=30, gt=0)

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
    MAX_PAYMENT_EVIDENCE_SIZE_BYTES: int = Field(
        default=5 * 1024 * 1024,
        gt=0,
    )
    MIN_PHOTOS_PER_LISTING: int = Field(
        default=2,
        gt=0,
    )

    @field_validator("JWT_SECRET_KEY")
    @classmethod
    def validate_jwt_secret(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("JWT_SECRET_KEY must be at least 32 characters long.")
        return value

    @field_validator("TOTP_ENCRYPTION_KEY")
    @classmethod
    def validate_totp_encryption_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None

        try:
            Fernet(value.get_secret_value().encode("ascii"))
        except (ValueError, UnicodeEncodeError):
            raise ValueError(
                "TOTP_ENCRYPTION_KEY must be a valid Fernet key."
            ) from None

        return value

    @model_validator(mode="after")
    def validate_azure_storage_connection_string(self) -> Self:
        connection_string = self.AZURE_STORAGE_CONNECTION_STRING
        if self.STORAGE_PROVIDER == "azure" and (
            connection_string is None or not connection_string.get_secret_value()
        ):
            raise ValueError(
                "AZURE_STORAGE_CONNECTION_STRING is required when "
                "STORAGE_PROVIDER is 'azure'."
            )
        return self

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
