import pytest
from sqlalchemy.exc import IntegrityError

from app.modules.catalogue.models import (
    CategoryTranslation,
    PropertyCategory,
    PropertyType,
    PropertyTypeTranslation,
)


def test_category_cannot_have_duplicate_translation_locale(db_session):
    category = PropertyCategory(slug="residential")
    db_session.add(category)
    db_session.commit()

    first_translation = CategoryTranslation(
        category_id=category.id,
        locale="en",
        label="Residential",
    )

    second_translation = CategoryTranslation(
        category_id=category.id,
        locale="en",
        label="Housing",
    )

    db_session.add(first_translation)
    db_session.commit()

    db_session.add(second_translation)

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_category_translation_rejects_unsupported_locale(db_session):
    category = PropertyCategory(slug="residential")
    db_session.add(category)
    db_session.commit()

    translation = CategoryTranslation(
        category_id=category.id,
        locale="fr",
        label="Résidentiel",
    )

    db_session.add(translation)

    with pytest.raises(IntegrityError):
        db_session.commit()


@pytest.mark.parametrize("label", ["", "   ", "\t", "\n", "\r", " \t\n\r "])
def test_category_translation_rejects_empty_label(db_session, label):
    category = PropertyCategory(slug="residential")
    db_session.add(category)
    db_session.commit()

    translation = CategoryTranslation(
        category_id=category.id,
        locale="en",
        label=label,
    )

    db_session.add(translation)

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_property_type_cannot_have_duplicate_slug_in_same_category(db_session):
    category = PropertyCategory(slug="residential")
    db_session.add(category)
    db_session.commit()

    first_type = PropertyType(
        category_id=category.id,
        slug="room",
    )
    db_session.add(first_type)
    db_session.commit()

    second_type = PropertyType(
        category_id=category.id,
        slug="room",
    )
    db_session.add(second_type)

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_property_type_can_share_slug_across_categories(db_session):
    residential = PropertyCategory(slug="residential")
    commercial = PropertyCategory(slug="commercial")

    db_session.add_all([residential, commercial])
    db_session.commit()

    room = PropertyType(
        category_id=residential.id,
        slug="room",
    )
    commercial_room = PropertyType(
        category_id=commercial.id,
        slug="room",
    )

    db_session.add_all([room, commercial_room])
    db_session.commit()

    assert room.id is not None
    assert commercial_room.id is not None


def test_property_type_cannot_have_duplicate_translation_locale(db_session):
    category = PropertyCategory(slug="residential")
    db_session.add(category)
    db_session.commit()

    property_type = PropertyType(
        category_id=category.id,
        slug="room",
    )
    db_session.add(property_type)
    db_session.commit()

    first_translation = PropertyTypeTranslation(
        property_type_id=property_type.id,
        locale="en",
        label="Room",
    )
    second_translation = PropertyTypeTranslation(
        property_type_id=property_type.id,
        locale="en",
        label="Bedroom",
    )

    db_session.add(first_translation)
    db_session.commit()

    db_session.add(second_translation)

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_property_type_translation_rejects_unsupported_locale(db_session):
    category = PropertyCategory(slug="residential")
    db_session.add(category)
    db_session.commit()

    property_type = PropertyType(
        category_id=category.id,
        slug="room",
    )
    db_session.add(property_type)
    db_session.commit()

    translation = PropertyTypeTranslation(
        property_type_id=property_type.id,
        locale="fr",
        label="Chambre",
    )
    db_session.add(translation)

    with pytest.raises(IntegrityError):
        db_session.commit()


@pytest.mark.parametrize("label", ["", "   ", "\t", "\n", "\r", " \t\n\r "])
def test_property_type_translation_rejects_empty_label(db_session, label):
    category = PropertyCategory(slug="residential")
    db_session.add(category)
    db_session.commit()

    property_type = PropertyType(
        category_id=category.id,
        slug="room",
    )
    db_session.add(property_type)
    db_session.commit()

    translation = PropertyTypeTranslation(
        property_type_id=property_type.id,
        locale="en",
        label=label,
    )
    db_session.add(translation)

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_category_cannot_have_duplicate_slug(db_session):
    first_category = PropertyCategory(slug="residential")
    second_category = PropertyCategory(slug="residential")

    db_session.add(first_category)
    db_session.commit()

    db_session.add(second_category)

    with pytest.raises(IntegrityError):
        db_session.commit()
