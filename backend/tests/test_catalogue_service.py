import uuid
from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import IntegrityError

from app.modules.catalogue.schemas import (
    PropertyCategoryCreate,
    PropertyCategoryStatusUpdate,
    PropertyCategoryUpdate,
    PropertyTypeCreate,
    PropertyTypeStatusUpdate,
    PropertyTypeUpdate,
    TranslationCreate,
)
from app.modules.catalogue.service import (
    CategoryNotFoundError,
    DuplicateCategorySlugError,
    DuplicatePropertyTypeSlugError,
    InvalidCategoryError,
    PropertyTypeNotFoundError,
    create_category,
    create_property_type,
    get_active_categories,
    get_active_property_types,
    set_category_status,
    set_property_type_status,
    update_category,
    update_property_type,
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
