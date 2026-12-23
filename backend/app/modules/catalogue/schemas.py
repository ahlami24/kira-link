import re
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

SupportedLocale = Literal["en", "om", "am"]


class TranslationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    locale: SupportedLocale
    label: str = Field(min_length=1, max_length=150)

    @field_validator("label")
    @classmethod
    def normalize_label(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("Translation label cannot be empty.")

        return value


class TranslationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    locale: SupportedLocale
    label: str


class PropertyCategoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    slug: str
    is_active: bool
    translations: list[TranslationResponse]


class PropertyTypeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    category_id: UUID
    slug: str
    is_active: bool
    translations: list[TranslationResponse]


def validate_unique_locales(
    translations: list[TranslationCreate],
) -> list[TranslationCreate]:
    locales = [translation.locale for translation in translations]

    if len(locales) != len(set(locales)):
        raise ValueError("Each locale can only appear once.")

    return translations


class PropertyCategoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str = Field(min_length=1, max_length=100)
    translations: list[TranslationCreate] = Field(min_length=1)

    @field_validator("slug")
    @classmethod
    def normalize_slug(cls, value: str) -> str:
        value = value.strip().lower()

        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value):
            raise ValueError(
                "Slug must be lowercase, letters, numbers, "
                "and single hyphens between words."
            )

        return value

    @field_validator("translations")
    @classmethod
    def check_unique_locales(
        cls,
        value: list[TranslationCreate],
    ) -> list[TranslationCreate]:
        return validate_unique_locales(value)


class PropertyCategoryUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    translations: list[TranslationCreate] = Field(min_length=1)

    @field_validator("translations")
    @classmethod
    def check_unique_locales(
        cls,
        value: list[TranslationCreate],
    ) -> list[TranslationCreate]:
        return validate_unique_locales(value)


class PropertyCategoryStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool


class PropertyTypeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str = Field(min_length=1, max_length=100)
    translations: list[TranslationCreate] = Field(min_length=1)

    @field_validator("slug")
    @classmethod
    def normalize_slug(cls, value: str) -> str:
        value = value.strip().lower()

        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value):
            raise ValueError(
                "Slug must be lowercase, letters, numbers, "
                "and single hyphens between words."
            )

        return value

    @field_validator("translations")
    @classmethod
    def check_unique_locales(
        cls,
        value: list[TranslationCreate],
    ) -> list[TranslationCreate]:
        return validate_unique_locales(value)


class PropertyTypeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    translations: list[TranslationCreate] = Field(min_length=1)

    @field_validator("translations")
    @classmethod
    def check_unique_locales(
        cls,
        value: list[TranslationCreate],
    ) -> list[TranslationCreate]:
        return validate_unique_locales(value)


class PropertyTypeStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool


RentalPeriod = Literal["hourly", "daily", "weekly", "monthly", "yearly"]


class PropertyTypeRentalPeriodUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period: RentalPeriod
    display_order: int = Field(ge=0)
    is_active: bool


class PropertyTypeRentalPeriodsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    periods: list[PropertyTypeRentalPeriodUpdate] = Field(
        min_length=5,
        max_length=5,
    )

    @model_validator(mode="after")
    def validate_periods(self):
        expected = {"hourly", "daily", "weekly", "monthly", "yearly"}
        supplied = {item.period for item in self.periods}

        if supplied != expected or len(supplied) != len(self.periods):
            raise ValueError(
                "All five supported rental periods must be provided exactly once."
            )

        if not any(item.is_active for item in self.periods):
            raise ValueError("At least one rental period must remain active.")

        return self


class PropertyTypeRentalPeriodResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    property_type_id: UUID
    period: RentalPeriod
    display_order: int
    is_active: bool
