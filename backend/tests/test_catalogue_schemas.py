import pytest
from pydantic import ValidationError

from app.modules.catalogue.schemas import (
    PropertyCategoryStatusUpdate,
    PropertyCategoryUpdate,
    PropertyFieldCreate,
    PropertyTypeUpdate,
)


def test_category_update_accepts_valid_translations():
    data = PropertyCategoryUpdate(
        translations=[
            {"locale": "en", "label": "Residential"},
            {"locale": "om", "label": "Mana jireenyaa"},
        ],
    )

    assert len(data.translations) == 2
    assert data.translations[0].label == "Residential"


def test_category_update_rejects_empty_translations():
    with pytest.raises(ValidationError):
        PropertyCategoryUpdate(translations=[])


def test_category_update_rejects_duplicate_locales():
    with pytest.raises(ValidationError):
        PropertyCategoryUpdate(
            translations=[
                {"locale": "en", "label": "Residential"},
                {"locale": "en", "label": "Housing"},
            ],
        )


def test_category_update_rejects_unsupported_locale():
    with pytest.raises(ValidationError):
        PropertyCategoryUpdate(
            translations=[
                {"locale": "fr", "label": "Résidentiel"},
            ],
        )


def test_category_update_rejects_slug():
    with pytest.raises(ValidationError):
        PropertyCategoryUpdate(
            slug="commercial",
            translations=[
                {"locale": "en", "label": "Residential"},
            ],
        )


def test_category_status_update_accepts_active():
    data = PropertyCategoryStatusUpdate(is_active=True)

    assert data.is_active is True


def test_category_status_update_accepts_inactive():
    data = PropertyCategoryStatusUpdate(is_active=False)

    assert data.is_active is False


def test_category_status_update_rejects_extra_fields():
    with pytest.raises(ValidationError):
        PropertyCategoryStatusUpdate(
            is_active=False,
            slug="residential",
        )


def test_property_type_update_accepts_valid_translations():
    data = PropertyTypeUpdate(
        translations=[
            {"locale": "en", "label": "Apartment"},
            {"locale": "om", "label": "Mana jireenyaa"},
        ],
    )

    assert len(data.translations) == 2
    assert data.translations[0].label == "Apartment"


def test_property_type_update_rejects_empty_translations():
    with pytest.raises(ValidationError):
        PropertyTypeUpdate(translations=[])


def test_property_type_update_rejects_duplicate_locales():
    with pytest.raises(ValidationError):
        PropertyTypeUpdate(
            translations=[
                {"locale": "en", "label": "Apartment"},
                {"locale": "en", "label": "Flat"},
            ],
        )


def test_property_type_update_rejects_unsupported_locale():
    with pytest.raises(ValidationError):
        PropertyTypeUpdate(
            translations=[
                {"locale": "fr", "label": "Appartement"},
            ],
        )


def test_property_type_update_rejects_slug():
    with pytest.raises(ValidationError):
        PropertyTypeUpdate(
            slug="house",
            translations=[
                {"locale": "en", "label": "Apartment"},
            ],
        )


def test_boolean_field_accepts_true_and_false_options_with_translations():
    field = PropertyFieldCreate(
        key="has_parking",
        field_type="boolean",
        translations=[
            {"locale": "en", "label": "Has parking?"},
            {"locale": "om", "label": "Paarkingii qaba?"},
        ],
        options=[
            {
                "value": "true",
                "translations": [
                    {"locale": "en", "label": "Yes"},
                    {"locale": "om", "label": "Eeyyee"},
                ],
            },
            {
                "value": "false",
                "translations": [
                    {"locale": "en", "label": "No"},
                    {"locale": "om", "label": "Lakki"},
                ],
            },
        ],
    )

    assert field.field_type == "boolean"
    assert {option.value for option in field.options} == {"true", "false"}


def test_boolean_field_rejects_missing_option():
    with pytest.raises(ValidationError, match="exactly 'true' and 'false'"):
        PropertyFieldCreate(
            key="has_parking",
            field_type="boolean",
            translations=[{"locale": "en", "label": "Has parking?"}],
            options=[
                {
                    "value": "true",
                    "translations": [{"locale": "en", "label": "Yes"}],
                },
            ],
        )


def test_boolean_field_rejects_inactive_option():
    with pytest.raises(ValidationError, match="Both boolean options must be active"):
        PropertyFieldCreate(
            key="has_parking",
            field_type="boolean",
            translations=[{"locale": "en", "label": "Has parking?"}],
            options=[
                {
                    "value": "true",
                    "translations": [{"locale": "en", "label": "Yes"}],
                },
                {
                    "value": "false",
                    "is_active": False,
                    "translations": [{"locale": "en", "label": "No"}],
                },
            ],
        )


def test_boolean_field_rejects_unexpected_option_values():
    with pytest.raises(ValidationError, match="exactly 'true' and 'false'"):
        PropertyFieldCreate(
            key="has_parking",
            field_type="boolean",
            translations=[{"locale": "en", "label": "Has parking?"}],
            options=[
                {
                    "value": "yes",
                    "translations": [{"locale": "en", "label": "Yes"}],
                },
                {
                    "value": "no",
                    "translations": [{"locale": "en", "label": "No"}],
                },
            ],
        )
