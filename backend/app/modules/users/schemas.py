from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
)

from app.modules.users.phone import normalize_phone_number


class UserRegister(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phone_number: str
    email: EmailStr | None = None
    password: str = Field(min_length=8, max_length=128)

    @field_validator("phone_number")
    @classmethod
    def validate_phone_number(cls, value: str) -> str:
        return normalize_phone_number(value)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value):
        if isinstance(value, str):
            value = value.strip().lower()
            return value or None

        return value


class UserResponse(BaseModel):
    id: UUID
    phone_number: str
    email: EmailStr | None
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserLogin(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phone_number: str
    password: str = Field(min_length=1, max_length=128)

    @field_validator("phone_number")
    @classmethod
    def validate_phone_number(cls, value: str) -> str:
        return normalize_phone_number(value)
