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


PropertyFieldType = Literal["text", "number", "boolean", "select"]


def validate_unique_field_translations(
    value: list[TranslationCreate],
) -> list[TranslationCreate]:
    locales = [item.locale for item in value]

    if len(locales) != len(set(locales)):
        raise ValueError("Each locale can only be provided once.")

    return value


class PropertyFieldOptionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str = Field(min_length=1, max_length=100)
    display_order: int = Field(default=0, ge=0)
    is_active: bool = True
    translations: list[TranslationCreate] = Field(min_length=1)

    @field_validator("value")
    @classmethod
    def normalize_value(cls, value: str) -> str:
        value = value.strip().lower()

        if not re.fullmatch(r"[a-z0-9]+(?:[-_][a-z0-9]+)*", value):
            raise ValueError(
                "Option value must contain lowercase letters, numbers, "
                "hyphens, or underscores."
            )

        return value

    @field_validator("translations")
    @classmethod
    def check_unique_locales(
        cls,
        value: list[TranslationCreate],
    ) -> list[TranslationCreate]:
        return validate_unique_field_translations(value)


class PropertyFieldOptionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    value: str
    display_order: int
    is_active: bool
    translations: list[TranslationResponse]


class PropertyFieldCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=100)
    field_type: PropertyFieldType
    translations: list[TranslationCreate] = Field(min_length=1)
    options: list[PropertyFieldOptionCreate] = Field(default_factory=list)

    @field_validator("key")
    @classmethod
    def normalize_key(cls, value: str) -> str:
        value = value.strip().lower()

        if not re.fullmatch(r"[a-z][a-z0-9_]*", value):
            raise ValueError(
                "Field key must start with a letter and contain "
                "only lowercase letters, numbers, and underscores."
            )

        return value

    @field_validator("translations")
    @classmethod
    def check_unique_locales(
        cls,
        value: list[TranslationCreate],
    ) -> list[TranslationCreate]:
        return validate_unique_field_translations(value)

    @model_validator(mode="after")
    def validate_options(self):
        option_values = {option.value for option in self.options}

        if self.field_type == "select":
            if not self.options:
                raise ValueError("Select fields must have at least one option.")
            if not any(option.is_active for option in self.options):
                raise ValueError("Select fields must have at least one active option.")

        elif self.field_type == "boolean":
            if option_values != {"true", "false"}:
                raise ValueError(
                    "Boolean fields must define exactly 'true' and 'false' options."
                )
            if not all(option.is_active for option in self.options):
                raise ValueError("Both boolean options must be active.")

        elif self.options:
            raise ValueError("Only select and boolean fields can have options.")

        if len(option_values) != len(self.options):
            raise ValueError("Option values must be unique within a field.")

        return self


class PropertyFieldStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool


class PropertyFieldResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    key: str
    field_type: PropertyFieldType
    is_active: bool
    translations: list[TranslationResponse]
    options: list[PropertyFieldOptionResponse]


class PropertyTypeFieldUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field_id: UUID
    is_required: bool
    display_order: int = Field(ge=0)
    is_active: bool = True


class PropertyTypeFieldsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fields: list[PropertyTypeFieldUpdate]

    @model_validator(mode="after")
    def validate_unique_fields(self):
        field_ids = [item.field_id for item in self.fields]

        if len(field_ids) != len(set(field_ids)):
            raise ValueError("A field can only be assigned once.")

        return self


class PropertyTypeFieldResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    property_type_id: UUID
    field_id: UUID
    is_required: bool
    display_order: int
    is_active: bool
    field: PropertyFieldResponse


class PublicPropertyTypeFieldResponse(BaseModel):
    key: str
    field_type: PropertyFieldType
    is_required: bool
    display_order: int
    label: str
    options: list[dict[str, str]] = Field(default_factory=list)


class PropertyFieldConfigurationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    translations: list[TranslationCreate] = Field(min_length=1)
    options: list[PropertyFieldOptionCreate] = Field(default_factory=list)

    @field_validator("translations")
    @classmethod
    def check_unique_locales(
        cls,
        value: list[TranslationCreate],
    ) -> list[TranslationCreate]:
        return validate_unique_field_translations(value)

    @model_validator(mode="after")
    def validate_unique_options(self):
        option_values = [option.value for option in self.options]

        if len(option_values) != len(set(option_values)):
            raise ValueError("Option values must be unique within a field.")

        return self
