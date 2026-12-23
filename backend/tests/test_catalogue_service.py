import uuid
from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import IntegrityError

from app.modules.catalogue.schemas import (
    PropertyCategoryCreate,
    PropertyCategoryStatusUpdate,
    PropertyCategoryUpdate,
    PropertyFieldConfigurationUpdate,
    PropertyFieldCreate,
    PropertyFieldOptionCreate,
    PropertyTypeCreate,
    PropertyTypeFieldsUpdate,
    PropertyTypeFieldUpdate,
    PropertyTypeStatusUpdate,
    PropertyTypeUpdate,
    TranslationCreate,
)
from app.modules.catalogue.service import (
    CategoryNotFoundError,
    DuplicateCategorySlugError,
    DuplicatePropertyFieldKeyError,
    DuplicatePropertyTypeSlugError,
    InvalidCategoryError,
    InvalidPropertyFieldConfigurationError,
    InvalidPropertyTypeFieldsError,
    PropertyFieldStatusUpdate,
    PropertyTypeNotFoundError,
    create_category,
    create_property_field,
    create_property_type,
    get_active_categories,
    get_active_property_type_fields,
    get_active_property_types,
    list_property_fields,
    set_category_status,
    set_property_type_status,
    update_category,
    update_property_field_configuration,
    update_property_field_status,
    update_property_type,
    update_property_type_fields,
)


def test_create_category_successfully(db_session):
    category_data = PropertyCategoryCreate(
        slug="residential",
        translations=[
            TranslationCreate(locale="en", label="Residential"),
            TranslationCreate(locale="om", label="Mana jireenyaa"),
            TranslationCreate(locale="am", label="መኖሪያ"),
        ],
    )

    category = create_category(db_session, category_data)

    assert category.id is not None
    assert category.slug == "residential"
    assert len(category.translations) == 3

    labels = {
        translation.locale: translation.label for translation in category.translations
    }

    assert labels["en"] == "Residential"
    assert labels["om"] == "Mana jireenyaa"
    assert labels["am"] == "መኖሪያ"


def test_update_category_replaces_translations(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
                TranslationCreate(locale="om", label="Mana jireenyaa"),
            ],
        ),
    )

    original_id = category.id

    updated_category = update_category(
        db_session,
        category.id,
        PropertyCategoryUpdate(
            translations=[
                TranslationCreate(locale="en", label="Housing"),
                TranslationCreate(locale="am", label="መኖሪያ"),
            ],
        ),
    )

    assert updated_category.id == original_id
    assert updated_category.slug == "residential"

    translations = {
        translation.locale: translation.label
        for translation in updated_category.translations
    }

    assert translations == {
        "en": "Housing",
        "am": "መኖሪያ",
    }


def test_update_inactive_category(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    category.is_active = False
    db_session.commit()

    updated_category = update_category(
        db_session,
        category.id,
        PropertyCategoryUpdate(
            translations=[
                TranslationCreate(locale="en", label="Housing"),
            ],
        ),
    )

    assert updated_category.is_active is False
    assert updated_category.translations[0].label == "Housing"


def test_update_nonexistent_category(db_session):
    with pytest.raises(CategoryNotFoundError):
        update_category(
            db_session,
            uuid.uuid4(),
            PropertyCategoryUpdate(
                translations=[
                    TranslationCreate(locale="en", label="Residential"),
                ],
            ),
        )


def test_deactivate_category(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    updated_category = set_category_status(
        db_session,
        category.id,
        PropertyCategoryStatusUpdate(is_active=False),
    )

    assert updated_category.id == category.id
    assert updated_category.is_active is False


def test_reactivate_category(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    category.is_active = False
    db_session.commit()

    updated_category = set_category_status(
        db_session,
        category.id,
        PropertyCategoryStatusUpdate(is_active=True),
    )

    assert updated_category.is_active is True


def test_set_status_for_nonexistent_category(db_session):
    with pytest.raises(CategoryNotFoundError):
        set_category_status(
            db_session,
            uuid.uuid4(),
            PropertyCategoryStatusUpdate(is_active=False),
        )


def test_reject_duplicate_category_slug(db_session):
    category_data = PropertyCategoryCreate(
        slug="residential",
        translations=[
            TranslationCreate(locale="en", label="Residential"),
        ],
    )

    create_category(db_session, category_data)

    with pytest.raises(DuplicateCategorySlugError):
        create_category(db_session, category_data)


def test_create_property_type_successfully(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    type_data = PropertyTypeCreate(
        slug="apartment",
        translations=[
            TranslationCreate(locale="en", label="Apartment"),
            TranslationCreate(locale="om", label="Mana jireenyaa"),
            TranslationCreate(locale="am", label="አፓርታማ"),
        ],
    )

    property_type = create_property_type(db_session, category.id, type_data)

    assert property_type.id is not None
    assert property_type.category_id == category.id
    assert property_type.slug == "apartment"
    assert len(property_type.translations) == 3
    assert property_type.is_active is True


def test_update_property_type_replaces_translations(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
                TranslationCreate(locale="om", label="Mana jireenyaa"),
            ],
        ),
    )

    original_id = property_type.id

    updated_type = update_property_type(
        db_session,
        category.id,
        property_type.id,
        PropertyTypeUpdate(
            translations=[
                TranslationCreate(locale="en", label="Flat"),
                TranslationCreate(locale="am", label="አፓርታማ"),
            ],
        ),
    )

    assert updated_type.id == original_id
    assert updated_type.slug == "apartment"
    assert updated_type.category_id == category.id

    translations = {
        translation.locale: translation.label
        for translation in updated_type.translations
    }

    assert translations == {
        "en": "Flat",
        "am": "አፓርታማ",
    }


def test_update_inactive_property_type(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
            ],
        ),
    )

    property_type.is_active = False
    db_session.commit()

    updated_type = update_property_type(
        db_session,
        category.id,
        property_type.id,
        PropertyTypeUpdate(
            translations=[
                TranslationCreate(locale="en", label="Flat"),
            ],
        ),
    )

    assert updated_type.is_active is False
    assert updated_type.translations[0].label == "Flat"


def test_update_nonexistent_property_type(db_session):
    with pytest.raises(PropertyTypeNotFoundError):
        update_property_type(
            db_session,
            uuid.uuid4(),
            uuid.uuid4(),
            PropertyTypeUpdate(
                translations=[
                    TranslationCreate(locale="en", label="Apartment"),
                ],
            ),
        )


def test_reject_duplicate_property_type_slug(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    type_data = PropertyTypeCreate(
        slug="apartment",
        translations=[
            TranslationCreate(locale="en", label="Apartment"),
        ],
    )

    create_property_type(db_session, category.id, type_data)

    with pytest.raises(DuplicatePropertyTypeSlugError):
        create_property_type(db_session, category.id, type_data)


def test_reject_property_type_for_inactive_category(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    category.is_active = False
    db_session.commit()

    type_data = PropertyTypeCreate(
        slug="apartment",
        translations=[
            TranslationCreate(locale="en", label="Apartment"),
        ],
    )

    with pytest.raises(InvalidCategoryError):
        create_property_type(db_session, category.id, type_data)


def test_reject_property_type_for_nonexistent_category(db_session):

    category_id = uuid.uuid4()
    type_data = PropertyTypeCreate(
        slug="apartment",
        translations=[
            TranslationCreate(locale="en", label="Apartment"),
        ],
    )

    with pytest.raises(InvalidCategoryError):
        create_property_type(db_session, category_id, type_data)


def test_same_property_type_slug_allowed_in_different_categories(db_session):
    residential = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    commercial = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="commercial",
            translations=[
                TranslationCreate(locale="en", label="Commercial"),
            ],
        ),
    )

    residential_type = create_property_type(
        db_session,
        residential.id,
        PropertyTypeCreate(
            slug="office",
            translations=[
                TranslationCreate(locale="en", label="Office"),
            ],
        ),
    )

    commercial_type = create_property_type(
        db_session,
        commercial.id,
        PropertyTypeCreate(
            slug="office",
            translations=[
                TranslationCreate(locale="en", label="Office"),
            ],
        ),
    )

    assert residential_type.slug == commercial_type.slug
    assert residential_type.category_id != commercial_type.category_id
    assert residential_type.id != commercial_type.id


def test_create_category_rolls_back_on_integrity_error():
    db_session = MagicMock()

    db_session.scalar.return_value = None

    integrity_error = IntegrityError(
        "INSERT INTO property_categories",
        {},
        Exception("Unexpected database error"),
    )

    db_session.commit.side_effect = integrity_error

    category_data = PropertyCategoryCreate(
        slug="residential",
        translations=[
            TranslationCreate(locale="en", label="Residential"),
        ],
    )

    with pytest.raises(IntegrityError):
        create_category(db_session, category_data)

    db_session.rollback.assert_called_once()


def test_duplicate_category_integrity_error_is_converted():
    db_session = MagicMock()
    db_session.scalar.return_value = None

    original_error = Exception("Duplicate key")
    original_error.diag = MagicMock(constraint_name="uq_property_categories_slug")

    integrity_error = IntegrityError(
        "INSERT INTO property_categories",
        {},
        original_error,
    )

    db_session.commit.side_effect = integrity_error

    category_data = PropertyCategoryCreate(
        slug="residential",
        translations=[
            TranslationCreate(locale="en", label="Residential"),
        ],
    )

    with pytest.raises(DuplicateCategorySlugError):
        create_category(db_session, category_data)

    db_session.rollback.assert_called_once()


def test_duplicate_property_type_integrity_error_is_converted():
    db_session = MagicMock()
    db_session.scalar.side_effect = [MagicMock(), None]

    original_error = Exception("Duplicate key")
    original_error.diag = MagicMock(constraint_name="uq_property_types_category_slug")

    integrity_error = IntegrityError(
        "INSERT INTO property_types",
        {},
        original_error,
    )

    db_session.commit.side_effect = integrity_error

    category_id = uuid.uuid4()
    type_data = PropertyTypeCreate(
        slug="apartment",
        translations=[
            TranslationCreate(locale="en", label="Apartment"),
        ],
    )

    with pytest.raises(DuplicatePropertyTypeSlugError):
        create_property_type(db_session, category_id, type_data)

    db_session.rollback.assert_called_once()


def test_create_property_type_rolls_back_on_integrity_error():
    db_session = MagicMock()
    db_session.scalar.side_effect = [MagicMock(), None]

    integrity_error = IntegrityError(
        "INSERT INTO property_types",
        {},
        Exception("Unexpected database error"),
    )

    db_session.commit.side_effect = integrity_error

    category_id = uuid.uuid4()
    type_data = PropertyTypeCreate(
        slug="apartment",
        translations=[
            TranslationCreate(locale="en", label="Apartment"),
        ],
    )

    with pytest.raises(IntegrityError):
        create_property_type(db_session, category_id, type_data)

    db_session.rollback.assert_called_once()


def test_get_active_categories(db_session):
    create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    categories = get_active_categories(db_session)

    assert len(categories) == 1
    assert categories[0].slug == "residential"


def test_get_active_categories_excludes_inactive(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    category.is_active = False
    db_session.commit()

    categories = get_active_categories(db_session)

    assert categories == []


def test_get_active_categories_includes_translations(db_session):
    create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
                TranslationCreate(locale="om", label="Mana jireenyaa"),
            ],
        ),
    )

    categories = get_active_categories(db_session)

    translations = {
        translation.locale: translation.label
        for translation in categories[0].translations
    }

    assert translations == {
        "en": "Residential",
        "om": "Mana jireenyaa",
    }


def test_get_active_property_types(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
                TranslationCreate(locale="om", label="Mana jireenyaa"),
            ],
        ),
    )

    property_types = get_active_property_types(db_session, category.id)

    assert len(property_types) == 1
    assert property_types[0].slug == "apartment"

    translations = {
        translation.locale: translation.label
        for translation in property_types[0].translations
    }

    assert translations["en"] == "Apartment"
    assert translations["om"] == "Mana jireenyaa"


def test_get_active_property_types_excludes_inactive(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
            ],
        ),
    )

    property_type.is_active = False
    db_session.commit()

    assert get_active_property_types(db_session, category.id) == []


def test_get_active_property_types_rejects_inactive_category(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    category.is_active = False
    db_session.commit()

    with pytest.raises(CategoryNotFoundError):
        get_active_property_types(db_session, category.id)


def test_get_active_property_types_rejects_nonexistent_category(db_session):
    with pytest.raises(CategoryNotFoundError):
        get_active_property_types(db_session, uuid.uuid4())


def test_update_property_type_through_wrong_category(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    another_category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="commercial",
            translations=[
                TranslationCreate(locale="en", label="Commercial"),
            ],
        ),
    )

    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
            ],
        ),
    )

    with pytest.raises(PropertyTypeNotFoundError):
        update_property_type(
            db_session,
            another_category.id,
            property_type.id,
            PropertyTypeUpdate(
                translations=[
                    TranslationCreate(locale="en", label="Flat"),
                ],
            ),
        )


def test_deactivate_property_type(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
            ],
        ),
    )

    updated_type = set_property_type_status(
        db_session,
        category.id,
        property_type.id,
        PropertyTypeStatusUpdate(is_active=False),
    )

    assert updated_type.id == property_type.id
    assert updated_type.is_active is False


def test_reactivate_property_type(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
            ],
        ),
    )

    property_type.is_active = False
    db_session.commit()

    updated_type = set_property_type_status(
        db_session,
        category.id,
        property_type.id,
        PropertyTypeStatusUpdate(is_active=True),
    )

    assert updated_type.is_active is True


def test_set_status_for_nonexistent_property_type(db_session):
    with pytest.raises(PropertyTypeNotFoundError):
        set_property_type_status(
            db_session,
            uuid.uuid4(),
            uuid.uuid4(),
            PropertyTypeStatusUpdate(is_active=False),
        )


def test_set_status_through_wrong_category(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )

    another_category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="commercial",
            translations=[
                TranslationCreate(locale="en", label="Commercial"),
            ],
        ),
    )

    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
            ],
        ),
    )

    with pytest.raises(PropertyTypeNotFoundError):
        set_property_type_status(
            db_session,
            another_category.id,
            property_type.id,
            PropertyTypeStatusUpdate(is_active=False),
        )


def test_create_property_field_with_select_options(db_session):
    field = create_property_field(
        db_session,
        PropertyFieldCreate(
            key="furnishing",
            field_type="select",
            translations=[
                TranslationCreate(locale="en", label="Furnishing"),
                TranslationCreate(locale="om", label="Meeshaa"),
            ],
            options=[
                PropertyFieldOptionCreate(
                    value="furnished",
                    display_order=0,
                    translations=[
                        TranslationCreate(locale="en", label="Yes"),
                        TranslationCreate(locale="om", label="Eeyyee"),
                    ],
                ),
                PropertyFieldOptionCreate(
                    value="unfurnished",
                    display_order=1,
                    translations=[
                        TranslationCreate(locale="en", label="No"),
                        TranslationCreate(locale="om", label="Lakki"),
                    ],
                ),
            ],
        ),
    )

    assert field.key == "furnishing"
    assert field.field_type == "select"
    assert len(field.translations) == 2
    assert len(field.options) == 2


def test_create_duplicate_property_field_key(db_session):
    data = PropertyFieldCreate(
        key="bedrooms",
        field_type="number",
        translations=[
            TranslationCreate(locale="en", label="Bedrooms"),
        ],
    )

    create_property_field(db_session, data)

    with pytest.raises(DuplicatePropertyFieldKeyError):
        create_property_field(db_session, data)


def test_create_select_field_without_active_options_fails():
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="at least one active option"):
        PropertyFieldCreate(
            key="bathrooms",
            field_type="select",
            translations=[
                TranslationCreate(locale="en", label="Bathrooms"),
            ],
            options=[
                PropertyFieldOptionCreate(
                    value="one",
                    is_active=False,
                    translations=[
                        TranslationCreate(locale="en", label="One"),
                    ],
                ),
            ],
        )


def test_update_field_configuration_preserves_deactivated_options(db_session):
    field = create_property_field(
        db_session,
        PropertyFieldCreate(
            key="furnishing",
            field_type="select",
            translations=[
                TranslationCreate(locale="en", label="Furnishing"),
            ],
            options=[
                PropertyFieldOptionCreate(
                    value="furnished",
                    translations=[
                        TranslationCreate(locale="en", label="Furnished"),
                    ],
                ),
                PropertyFieldOptionCreate(
                    value="unfurnished",
                    translations=[
                        TranslationCreate(locale="en", label="Unfurnished"),
                    ],
                ),
            ],
        ),
    )

    furnished = next(option for option in field.options if option.value == "furnished")
    original_option_id = furnished.id

    updated = update_property_field_configuration(
        db_session,
        field.id,
        PropertyFieldConfigurationUpdate(
            translations=[
                TranslationCreate(locale="en", label="Furniture status"),
                TranslationCreate(locale="am", label="የቤት ዕቃ ሁኔታ"),
            ],
            options=[
                PropertyFieldOptionCreate(
                    value="furnished",
                    display_order=1,
                    translations=[
                        TranslationCreate(locale="en", label="Fully furnished"),
                    ],
                ),
            ],
        ),
    )

    assert len(updated.translations) == 2

    options = {option.value: option for option in updated.options}

    assert options["furnished"].id == original_option_id
    assert options["furnished"].is_active is True
    assert options["furnished"].translations[0].label == "Fully furnished"
    assert options["unfurnished"].is_active is False


def test_update_select_field_rejects_no_active_options(db_session):
    field = create_property_field(
        db_session,
        PropertyFieldCreate(
            key="parking",
            field_type="select",
            translations=[
                TranslationCreate(locale="en", label="Parking"),
            ],
            options=[
                PropertyFieldOptionCreate(
                    value="available",
                    translations=[
                        TranslationCreate(locale="en", label="Available"),
                    ],
                ),
            ],
        ),
    )

    with pytest.raises(InvalidPropertyFieldConfigurationError):
        update_property_field_configuration(
            db_session,
            field.id,
            PropertyFieldConfigurationUpdate(
                translations=[
                    TranslationCreate(locale="en", label="Parking"),
                ],
                options=[
                    PropertyFieldOptionCreate(
                        value="available",
                        is_active=False,
                        translations=[
                            TranslationCreate(locale="en", label="Available"),
                        ],
                    ),
                ],
            ),
        )


def test_update_property_type_fields_replaces_assignments(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )
    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
            ],
        ),
    )

    bedrooms = create_property_field(
        db_session,
        PropertyFieldCreate(
            key="bedrooms",
            field_type="number",
            translations=[
                TranslationCreate(locale="en", label="Bedrooms"),
            ],
        ),
    )
    bathrooms = create_property_field(
        db_session,
        PropertyFieldCreate(
            key="bathrooms",
            field_type="number",
            translations=[
                TranslationCreate(locale="en", label="Bathrooms"),
            ],
        ),
    )

    update_property_type_fields(
        db_session,
        property_type.id,
        PropertyTypeFieldsUpdate(
            fields=[
                PropertyTypeFieldUpdate(
                    field_id=bedrooms.id,
                    is_required=True,
                    display_order=0,
                ),
                PropertyTypeFieldUpdate(
                    field_id=bathrooms.id,
                    is_required=False,
                    display_order=1,
                ),
            ],
        ),
    )

    result = update_property_type_fields(
        db_session,
        property_type.id,
        PropertyTypeFieldsUpdate(
            fields=[
                PropertyTypeFieldUpdate(
                    field_id=bedrooms.id,
                    is_required=False,
                    display_order=2,
                ),
            ],
        ),
    )

    assignments = {item.field_id: item for item in result}

    assert assignments[bedrooms.id].is_active is True
    assert assignments[bedrooms.id].is_required is False
    assert assignments[bathrooms.id].is_active is False


def test_assigning_inactive_field_is_rejected(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )
    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
            ],
        ),
    )
    field = create_property_field(
        db_session,
        PropertyFieldCreate(
            key="bedrooms",
            field_type="number",
            translations=[
                TranslationCreate(locale="en", label="Bedrooms"),
            ],
        ),
    )

    update_property_field_status(
        db_session,
        field.id,
        PropertyFieldStatusUpdate(is_active=False),
    )

    with pytest.raises(InvalidPropertyTypeFieldsError):
        update_property_type_fields(
            db_session,
            property_type.id,
            PropertyTypeFieldsUpdate(
                fields=[
                    PropertyTypeFieldUpdate(
                        field_id=field.id,
                        is_required=True,
                        display_order=0,
                    ),
                ],
            ),
        )


def test_public_fields_resolve_locale_and_hide_inactive_options(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )
    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
            ],
        ),
    )
    field = create_property_field(
        db_session,
        PropertyFieldCreate(
            key="furnishing",
            field_type="select",
            translations=[
                TranslationCreate(locale="en", label="Furnishing"),
                TranslationCreate(locale="om", label="Meeshaa"),
            ],
            options=[
                PropertyFieldOptionCreate(
                    value="furnished",
                    translations=[
                        TranslationCreate(locale="en", label="Furnished"),
                    ],
                ),
                PropertyFieldOptionCreate(
                    value="unfurnished",
                    is_active=False,
                    translations=[
                        TranslationCreate(locale="en", label="Unfurnished"),
                    ],
                ),
            ],
        ),
    )

    update_property_type_fields(
        db_session,
        property_type.id,
        PropertyTypeFieldsUpdate(
            fields=[
                PropertyTypeFieldUpdate(
                    field_id=field.id,
                    is_required=True,
                    display_order=0,
                ),
            ],
        ),
    )

    result = get_active_property_type_fields(
        db_session,
        property_type.id,
        "om",
    )

    assert len(result) == 1
    assert result[0].key == "furnishing"
    assert result[0].label == "Meeshaa"
    assert result[0].is_required is True
    assert result[0].options == [
        {"value": "furnished", "label": "Furnished"},
    ]


def test_list_property_fields_includes_inactive_definitions(db_session):
    field = create_property_field(
        db_session,
        PropertyFieldCreate(
            key="bedrooms",
            field_type="number",
            translations=[
                TranslationCreate(locale="en", label="Bedrooms"),
            ],
        ),
    )

    update_property_field_status(
        db_session,
        field.id,
        PropertyFieldStatusUpdate(is_active=False),
    )

    result = list_property_fields(db_session)

    assert len(result) == 1
    assert result[0].id == field.id
    assert result[0].is_active is False


def test_public_boolean_field_returns_localized_yes_no_options(db_session):
    category = create_category(
        db_session,
        PropertyCategoryCreate(
            slug="residential",
            translations=[
                TranslationCreate(locale="en", label="Residential"),
            ],
        ),
    )
    property_type = create_property_type(
        db_session,
        category.id,
        PropertyTypeCreate(
            slug="apartment",
            translations=[
                TranslationCreate(locale="en", label="Apartment"),
            ],
        ),
    )
    field = create_property_field(
        db_session,
        PropertyFieldCreate(
            key="has_parking",
            field_type="boolean",
            translations=[
                TranslationCreate(locale="en", label="Has parking?"),
                TranslationCreate(locale="om", label="Paarkingii qaba?"),
            ],
            options=[
                PropertyFieldOptionCreate(
                    value="true",
                    display_order=0,
                    translations=[
                        TranslationCreate(locale="en", label="Yes"),
                        TranslationCreate(locale="om", label="Eeyyee"),
                    ],
                ),
                PropertyFieldOptionCreate(
                    value="false",
                    display_order=1,
                    translations=[
                        TranslationCreate(locale="en", label="No"),
                        TranslationCreate(locale="om", label="Lakki"),
                    ],
                ),
            ],
        ),
    )

    update_property_type_fields(
        db_session,
        property_type.id,
        PropertyTypeFieldsUpdate(
            fields=[
                PropertyTypeFieldUpdate(
                    field_id=field.id,
                    is_required=True,
                    display_order=0,
                ),
            ],
        ),
    )

    result = get_active_property_type_fields(
        db_session,
        property_type.id,
        "om",
    )

    assert len(result) == 1
    assert result[0].key == "has_parking"
    assert result[0].field_type == "boolean"
    assert result[0].label == "Paarkingii qaba?"
    assert result[0].is_required is True
    assert result[0].options == [
        {"value": "true", "label": "Eeyyee"},
        {"value": "false", "label": "Lakki"},
    ]
