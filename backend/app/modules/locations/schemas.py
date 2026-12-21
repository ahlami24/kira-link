import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SupportedLocale = Literal["en", "om", "am"]


class LocationTranslationCreate(BaseModel):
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


class LocationTranslationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    locale: SupportedLocale
    label: str


def validate_unique_locales(
    translations: list[LocationTranslationCreate],
) -> list[LocationTranslationCreate]:
    locales = [translation.locale for translation in translations]

    if len(locales) != len(set(locales)):
        raise ValueError("Each locale can only appear once.")

    return translations


class TownResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    slug: str
    primary_language: SupportedLocale
    is_active: bool
    translations: list[LocationTranslationResponse]


class TownCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str = Field(min_length=1, max_length=100)
    primary_language: SupportedLocale = "om"
    translations: list[LocationTranslationCreate] = Field(min_length=1)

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
        value: list[LocationTranslationCreate],
    ) -> list[LocationTranslationCreate]:
        return validate_unique_locales(value)


class TownUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    translations: list[LocationTranslationCreate] | None = Field(
        default=None,
        min_length=1,
    )
    primary_language: SupportedLocale | None = None

    @model_validator(mode="after")
    def require_mutable_fields(self) -> "TownUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one town field must be provided.")
        if "translations" in self.model_fields_set and self.translations is None:
            raise ValueError("Translations cannot be null.")
        if (
            "primary_language" in self.model_fields_set
            and self.primary_language is None
        ):
            raise ValueError("Primary language cannot be null.")
        return self

    @field_validator("translations")
    @classmethod
    def check_unique_locales(
        cls,
        value: list[LocationTranslationCreate] | None,
    ) -> list[LocationTranslationCreate] | None:
        if value is None:
            return None
        return validate_unique_locales(value)


class TownStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool


class NeighborhoodResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    town_id: UUID
    slug: str
    is_active: bool
    translations: list[LocationTranslationResponse]


class NeighborhoodCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str = Field(min_length=1, max_length=100)
    translations: list[LocationTranslationCreate] = Field(min_length=1)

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
        value: list[LocationTranslationCreate],
    ) -> list[LocationTranslationCreate]:
        return validate_unique_locales(value)


class NeighborhoodUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    translations: list[LocationTranslationCreate] = Field(min_length=1)

    @field_validator("translations")
    @classmethod
    def check_unique_locales(
        cls,
        value: list[LocationTranslationCreate],
    ) -> list[LocationTranslationCreate]:
        return validate_unique_locales(value)


class NeighborhoodStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool


class AreaResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    neighborhood_id: UUID
    slug: str
    is_active: bool
    translations: list[LocationTranslationResponse]


class AreaCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str = Field(min_length=1, max_length=100)
    translations: list[LocationTranslationCreate] = Field(min_length=1)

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
        value: list[LocationTranslationCreate],
    ) -> list[LocationTranslationCreate]:
        return validate_unique_locales(value)


class AreaUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    translations: list[LocationTranslationCreate] = Field(min_length=1)

    @field_validator("translations")
    @classmethod
    def check_unique_locales(
        cls,
        value: list[LocationTranslationCreate],
    ) -> list[LocationTranslationCreate]:
        return validate_unique_locales(value)


class AreaStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool
