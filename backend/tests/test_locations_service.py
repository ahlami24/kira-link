import uuid
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.modules.locations.schemas import (
    AreaCreate,
    AreaStatusUpdate,
    AreaUpdate,
    LocationTranslationCreate,
    NeighborhoodCreate,
    NeighborhoodUpdate,
    TownCreate,
    TownStatusUpdate,
    TownUpdate,
)
from app.modules.locations.service import (
    AreaNotFoundError,
    DuplicateAreaSlugError,
    DuplicateNeighborhoodSlugError,
    DuplicateTownSlugError,
    InvalidNeighborhoodError,
    InvalidTownError,
    NeighborhoodNotFoundError,
    NeighborhoodStatusUpdate,
    TownNotFoundError,
    create_area,
    create_neighborhood,
    create_town,
    get_active_areas,
    get_active_towns,
    get_available_neighborhoods,
    set_area_status,
    set_neighborhood_status,
    set_town_status,
    update_area,
    update_neighborhood,
    update_town,
)


def test_create_town_successfully(db_session):
    town_data = TownCreate(
        slug="shashamane",
        translations=[
            LocationTranslationCreate(locale="en", label="Shashamane"),
            LocationTranslationCreate(locale="om", label="Shashamannee"),
            LocationTranslationCreate(locale="am", label="ሻሸመኔ"),
        ],
    )

    town = create_town(db_session, town_data)

    assert town.id is not None
    assert town.slug == "shashamane"
    assert town.is_active is True
    assert len(town.translations) == 3

    labels = {
        translation.locale: translation.label for translation in town.translations
    }

    assert labels["en"] == "Shashamane"
    assert labels["om"] == "Shashamannee"
    assert labels["am"] == "ሻሸመኔ"
    assert town.primary_language == "om"


def test_create_town_with_selected_primary_language(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="adama",
            primary_language="am",
            translations=[
                LocationTranslationCreate(locale="en", label="Adama"),
            ],
        ),
    )

    assert town.primary_language == "am"


def test_town_schema_rejects_unsupported_primary_language():
    with pytest.raises(ValidationError):
        TownCreate(
            slug="adama",
            primary_language="fr",
            translations=[
                LocationTranslationCreate(locale="en", label="Adama"),
            ],
        )


def test_town_database_rejects_unsupported_primary_language(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
            ],
        ),
    )
    town.primary_language = "fr"

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


def test_update_town_primary_language_without_replacing_translations(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
            ],
        ),
    )

    updated_town = update_town(
        db_session,
        town.id,
        TownUpdate(primary_language="en"),
    )

    assert updated_town.primary_language == "en"
    assert [translation.label for translation in updated_town.translations] == [
        "Shashamane"
    ]


def test_reject_duplicate_town_slug(db_session):
    town_data = TownCreate(
        slug="shashamane",
        translations=[
            LocationTranslationCreate(locale="en", label="Shashamane"),
        ],
    )

    create_town(db_session, town_data)

    with pytest.raises(DuplicateTownSlugError):
        create_town(db_session, town_data)


def test_duplicate_town_integrity_error_is_converted():
    db_session = MagicMock()
    db_session.scalar.return_value = None

    original_error = Exception("Duplicate key")
    original_error.diag = MagicMock(constraint_name="uq_towns_slug")

    integrity_error = IntegrityError(
        "INSERT INTO towns",
        {},
        original_error,
    )

    db_session.commit.side_effect = integrity_error

    town_data = TownCreate(
        slug="shashamane",
        translations=[
            LocationTranslationCreate(locale="en", label="Shashamane"),
        ],
    )

    with pytest.raises(DuplicateTownSlugError):
        create_town(db_session, town_data)

    db_session.rollback.assert_called_once()


def test_create_town_rolls_back_on_integrity_error():
    db_session = MagicMock()
    db_session.scalar.return_value = None

    integrity_error = IntegrityError(
        "INSERT INTO towns",
        {},
        Exception("Unexpected database error"),
    )

    db_session.commit.side_effect = integrity_error

    town_data = TownCreate(
        slug="shashamane",
        translations=[
            LocationTranslationCreate(locale="en", label="Shashamane"),
        ],
    )

    with pytest.raises(IntegrityError):
        create_town(db_session, town_data)

    db_session.rollback.assert_called_once()


def test_update_town_replaces_translations(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
                LocationTranslationCreate(locale="om", label="Shashamannee"),
            ],
        ),
    )

    original_id = town.id

    updated_town = update_town(
        db_session,
        town.id,
        TownUpdate(
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Shashamane Town",
                ),
                LocationTranslationCreate(
                    locale="am",
                    label="ሻሸመኔ",
                ),
            ],
        ),
    )

    assert updated_town.id == original_id
    assert updated_town.slug == "shashamane"

    translations = {
        translation.locale: translation.label
        for translation in updated_town.translations
    }

    assert translations == {
        "en": "Shashamane Town",
        "am": "ሻሸመኔ",
    }


def test_update_nonexistent_town(db_session):
    with pytest.raises(TownNotFoundError):
        update_town(
            db_session,
            uuid.uuid4(),
            TownUpdate(
                translations=[
                    LocationTranslationCreate(
                        locale="en",
                        label="Shashamane",
                    ),
                ],
            ),
        )


def test_deactivate_town(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
            ],
        ),
    )

    updated_town = set_town_status(
        db_session,
        town.id,
        TownStatusUpdate(is_active=False),
    )

    assert updated_town.id == town.id
    assert updated_town.is_active is False


def test_reactivate_town(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
            ],
        ),
    )

    set_town_status(
        db_session,
        town.id,
        TownStatusUpdate(is_active=False),
    )

    updated_town = set_town_status(
        db_session,
        town.id,
        TownStatusUpdate(is_active=True),
    )

    assert updated_town.is_active is True


def test_set_status_for_nonexistent_town(db_session):
    with pytest.raises(TownNotFoundError):
        set_town_status(
            db_session,
            uuid.uuid4(),
            TownStatusUpdate(is_active=False),
        )


def test_get_active_towns(db_session):
    create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
            ],
        ),
    )

    towns = get_active_towns(db_session)

    assert len(towns) == 1
    assert towns[0].slug == "shashamane"
    assert towns[0].translations[0].label == "Shashamane"


def test_get_active_towns_excludes_inactive(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
            ],
        ),
    )

    set_town_status(
        db_session,
        town.id,
        TownStatusUpdate(is_active=False),
    )

    towns = get_active_towns(db_session)

    assert towns == []


def test_create_neighborhood_successfully(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Shashamane",
                ),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Abosto",
                ),
                LocationTranslationCreate(
                    locale="om",
                    label="Abostoo",
                ),
            ],
        ),
    )

    assert neighborhood.id is not None
    assert neighborhood.town_id == town.id
    assert neighborhood.slug == "abosto"
    assert neighborhood.is_active is True
    assert len(neighborhood.translations) == 2

    # Creating a neighborhood does not require an area.
    assert neighborhood.areas == []


def test_create_neighborhood_for_nonexistent_town(db_session):
    with pytest.raises(InvalidTownError):
        create_neighborhood(
            db_session,
            uuid.uuid4(),
            NeighborhoodCreate(
                slug="abosto",
                translations=[
                    LocationTranslationCreate(
                        locale="en",
                        label="Abosto",
                    ),
                ],
            ),
        )


def test_create_neighborhood_for_inactive_town(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Shashamane",
                ),
            ],
        ),
    )

    set_town_status(
        db_session,
        town.id,
        TownStatusUpdate(is_active=False),
    )

    with pytest.raises(InvalidTownError):
        create_neighborhood(
            db_session,
            town.id,
            NeighborhoodCreate(
                slug="abosto",
                translations=[
                    LocationTranslationCreate(
                        locale="en",
                        label="Abosto",
                    ),
                ],
            ),
        )


def test_reject_duplicate_neighborhood_slug_within_town(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Shashamane",
                ),
            ],
        ),
    )

    neighborhood_data = NeighborhoodCreate(
        slug="abosto",
        translations=[
            LocationTranslationCreate(
                locale="en",
                label="Abosto",
            ),
        ],
    )

    create_neighborhood(db_session, town.id, neighborhood_data)

    with pytest.raises(DuplicateNeighborhoodSlugError):
        create_neighborhood(db_session, town.id, neighborhood_data)


def test_duplicate_neighborhood_integrity_error_is_converted():
    db_session = MagicMock()
    db_session.get.return_value = MagicMock(is_active=True)
    db_session.scalar.return_value = None

    original_error = Exception("Duplicate key")
    original_error.diag = MagicMock(constraint_name="uq_neighborhoods_town_slug")

    integrity_error = IntegrityError(
        "INSERT INTO neighborhoods",
        {},
        original_error,
    )

    db_session.commit.side_effect = integrity_error

    neighborhood_data = NeighborhoodCreate(
        slug="abosto",
        translations=[
            LocationTranslationCreate(
                locale="en",
                label="Abosto",
            ),
        ],
    )

    with pytest.raises(DuplicateNeighborhoodSlugError):
        create_neighborhood(
            db_session,
            uuid.uuid4(),
            neighborhood_data,
        )

    db_session.rollback.assert_called_once()


def test_update_neighborhood_replaces_translations(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Shashamane",
                ),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Abosto",
                ),
                LocationTranslationCreate(
                    locale="om",
                    label="Abostoo",
                ),
            ],
        ),
    )

    original_id = neighborhood.id

    updated_neighborhood = update_neighborhood(
        db_session,
        neighborhood.id,
        NeighborhoodUpdate(
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Abosto Neighborhood",
                ),
                LocationTranslationCreate(
                    locale="am",
                    label="አቦስቶ",
                ),
            ],
        ),
    )

    assert updated_neighborhood.id == original_id
    assert updated_neighborhood.slug == "abosto"
    assert updated_neighborhood.town_id == town.id

    translations = {
        translation.locale: translation.label
        for translation in updated_neighborhood.translations
    }

    assert translations == {
        "en": "Abosto Neighborhood",
        "am": "አቦስቶ",
    }


def test_update_nonexistent_neighborhood(db_session):
    with pytest.raises(NeighborhoodNotFoundError):
        update_neighborhood(
            db_session,
            uuid.uuid4(),
            NeighborhoodUpdate(
                translations=[
                    LocationTranslationCreate(
                        locale="en",
                        label="Abosto",
                    ),
                ],
            ),
        )


def test_deactivate_neighborhood(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(locale="en", label="Abosto"),
            ],
        ),
    )

    updated = set_neighborhood_status(
        db_session,
        neighborhood.id,
        NeighborhoodStatusUpdate(is_active=False),
    )

    assert updated.is_active is False


def test_reactivate_neighborhood(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(locale="en", label="Abosto"),
            ],
        ),
    )

    set_neighborhood_status(
        db_session,
        neighborhood.id,
        NeighborhoodStatusUpdate(is_active=False),
    )

    updated = set_neighborhood_status(
        db_session,
        neighborhood.id,
        NeighborhoodStatusUpdate(is_active=True),
    )

    assert updated.is_active is True


def test_set_status_for_nonexistent_neighborhood(db_session):
    with pytest.raises(NeighborhoodNotFoundError):
        set_neighborhood_status(
            db_session,
            uuid.uuid4(),
            NeighborhoodStatusUpdate(is_active=False),
        )


def test_create_area_successfully(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Shashamane",
                ),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Abosto",
                ),
            ],
        ),
    )

    area = create_area(
        db_session,
        neighborhood.id,
        AreaCreate(
            slug="area-01",
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Area 01",
                ),
                LocationTranslationCreate(
                    locale="om",
                    label="Naannoo 01",
                ),
            ],
        ),
    )

    assert area.id is not None
    assert area.neighborhood_id == neighborhood.id
    assert area.slug == "area-01"
    assert area.is_active is True
    assert len(area.translations) == 2

    labels = {
        translation.locale: translation.label for translation in area.translations
    }

    assert labels == {
        "en": "Area 01",
        "om": "Naannoo 01",
    }


def test_create_area_for_nonexistent_neighborhood(db_session):
    with pytest.raises(InvalidNeighborhoodError):
        create_area(
            db_session,
            uuid.uuid4(),
            AreaCreate(
                slug="area-01",
                translations=[
                    LocationTranslationCreate(
                        locale="en",
                        label="Area 01",
                    ),
                ],
            ),
        )


def test_create_area_for_inactive_neighborhood(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Shashamane",
                ),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Abosto",
                ),
            ],
        ),
    )

    set_neighborhood_status(
        db_session,
        neighborhood.id,
        NeighborhoodStatusUpdate(is_active=False),
    )

    with pytest.raises(InvalidNeighborhoodError):
        create_area(
            db_session,
            neighborhood.id,
            AreaCreate(
                slug="area-01",
                translations=[
                    LocationTranslationCreate(
                        locale="en",
                        label="Area 01",
                    ),
                ],
            ),
        )


def test_create_area_for_neighborhood_with_inactive_town(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Shashamane",
                ),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Abosto",
                ),
            ],
        ),
    )

    set_town_status(
        db_session,
        town.id,
        TownStatusUpdate(is_active=False),
    )

    with pytest.raises(InvalidNeighborhoodError):
        create_area(
            db_session,
            neighborhood.id,
            AreaCreate(
                slug="area-01",
                translations=[
                    LocationTranslationCreate(
                        locale="en",
                        label="Area 01",
                    ),
                ],
            ),
        )


def test_reject_duplicate_area_slug_within_neighborhood(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Shashamane",
                ),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Abosto",
                ),
            ],
        ),
    )

    area_data = AreaCreate(
        slug="area-01",
        translations=[
            LocationTranslationCreate(
                locale="en",
                label="Area 01",
            ),
        ],
    )

    create_area(db_session, neighborhood.id, area_data)

    with pytest.raises(DuplicateAreaSlugError):
        create_area(db_session, neighborhood.id, area_data)


def test_same_area_slug_allowed_in_different_neighborhoods(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Shashamane",
                ),
            ],
        ),
    )

    abosto = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(locale="en", label="Abosto"),
            ],
        ),
    )

    arada = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="arada",
            translations=[
                LocationTranslationCreate(locale="en", label="Arada"),
            ],
        ),
    )

    area_data = AreaCreate(
        slug="area-01",
        translations=[
            LocationTranslationCreate(locale="en", label="Area 01"),
        ],
    )

    first_area = create_area(db_session, abosto.id, area_data)
    second_area = create_area(db_session, arada.id, area_data)

    assert first_area.slug == second_area.slug
    assert first_area.neighborhood_id != second_area.neighborhood_id
    assert first_area.id != second_area.id


def test_duplicate_area_integrity_error_is_converted():
    db_session = MagicMock()

    neighborhood = MagicMock()
    neighborhood.id = uuid.uuid4()
    db_session.scalar.side_effect = [neighborhood, None]

    original_error = Exception("Duplicate key")
    original_error.diag = MagicMock(constraint_name="uq_areas_neighborhood_slug")

    integrity_error = IntegrityError(
        "INSERT INTO areas",
        {},
        original_error,
    )

    db_session.commit.side_effect = integrity_error

    area_data = AreaCreate(
        slug="area-01",
        translations=[
            LocationTranslationCreate(
                locale="en",
                label="Area 01",
            ),
        ],
    )

    with pytest.raises(DuplicateAreaSlugError):
        create_area(db_session, neighborhood.id, area_data)

    db_session.rollback.assert_called_once()


def test_update_area_replaces_translations(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Shashamane",
                ),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Abosto",
                ),
            ],
        ),
    )

    area = create_area(
        db_session,
        neighborhood.id,
        AreaCreate(
            slug="area-01",
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Area 01",
                ),
                LocationTranslationCreate(
                    locale="om",
                    label="Naannoo 01",
                ),
            ],
        ),
    )

    original_id = area.id

    updated_area = update_area(
        db_session,
        area.id,
        AreaUpdate(
            translations=[
                LocationTranslationCreate(
                    locale="en",
                    label="Area One",
                ),
                LocationTranslationCreate(
                    locale="am",
                    label="አካባቢ አንድ",
                ),
            ],
        ),
    )

    assert updated_area.id == original_id
    assert updated_area.slug == "area-01"
    assert updated_area.neighborhood_id == neighborhood.id

    translations = {
        translation.locale: translation.label
        for translation in updated_area.translations
    }

    assert translations == {
        "en": "Area One",
        "am": "አካባቢ አንድ",
    }


def test_update_nonexistent_area(db_session):
    with pytest.raises(AreaNotFoundError):
        update_area(
            db_session,
            uuid.uuid4(),
            AreaUpdate(
                translations=[
                    LocationTranslationCreate(
                        locale="en",
                        label="Updated Area",
                    )
                ]
            ),
        )


def test_deactivate_area(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(locale="en", label="Abosto"),
            ],
        ),
    )

    area = create_area(
        db_session,
        neighborhood.id,
        AreaCreate(
            slug="area-01",
            translations=[
                LocationTranslationCreate(locale="en", label="Area 01"),
            ],
        ),
    )

    updated_area = set_area_status(
        db_session,
        area.id,
        AreaStatusUpdate(is_active=False),
    )

    assert updated_area.is_active is False
    assert updated_area.id == area.id


def test_reactivate_area(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(locale="en", label="Abosto"),
            ],
        ),
    )

    area = create_area(
        db_session,
        neighborhood.id,
        AreaCreate(
            slug="area-01",
            translations=[
                LocationTranslationCreate(locale="en", label="Area 01"),
            ],
        ),
    )

    set_area_status(
        db_session,
        area.id,
        AreaStatusUpdate(is_active=False),
    )

    updated_area = set_area_status(
        db_session,
        area.id,
        AreaStatusUpdate(is_active=True),
    )

    assert updated_area.is_active is True
    assert updated_area.id == area.id


def test_set_status_for_nonexistent_area(db_session):
    with pytest.raises(AreaNotFoundError):
        set_area_status(
            db_session,
            uuid.uuid4(),
            AreaStatusUpdate(is_active=False),
        )


def test_get_active_areas_returns_areas_with_translations(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(locale="en", label="Abosto"),
            ],
        ),
    )

    area = create_area(
        db_session,
        neighborhood.id,
        AreaCreate(
            slug="area-01",
            translations=[
                LocationTranslationCreate(locale="en", label="Area 01"),
                LocationTranslationCreate(locale="om", label="Naannoo 01"),
            ],
        ),
    )

    areas = get_active_areas(db_session, neighborhood.id)

    assert len(areas) == 1
    assert areas[0].id == area.id
    assert areas[0].slug == "area-01"
    assert areas[0].is_active is True

    labels = {
        translation.locale: translation.label for translation in areas[0].translations
    }

    assert labels == {
        "en": "Area 01",
        "om": "Naannoo 01",
    }


def test_get_active_areas_excludes_inactive_areas(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(locale="en", label="Abosto"),
            ],
        ),
    )

    area = create_area(
        db_session,
        neighborhood.id,
        AreaCreate(
            slug="area-01",
            translations=[
                LocationTranslationCreate(locale="en", label="Area 01"),
            ],
        ),
    )

    set_area_status(
        db_session,
        area.id,
        AreaStatusUpdate(is_active=False),
    )

    areas = get_active_areas(db_session, neighborhood.id)

    assert areas == []


def test_get_active_areas_excludes_areas_of_inactive_neighborhood(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(locale="en", label="Abosto"),
            ],
        ),
    )

    area = create_area(
        db_session,
        neighborhood.id,
        AreaCreate(
            slug="area-01",
            translations=[
                LocationTranslationCreate(locale="en", label="Area 01"),
            ],
        ),
    )

    set_neighborhood_status(
        db_session,
        neighborhood.id,
        NeighborhoodStatusUpdate(is_active=False),
    )

    assert area.is_active is True

    with pytest.raises(
        NeighborhoodNotFoundError,
        match="Neighborhood not found.",
    ):
        get_active_areas(db_session, neighborhood.id)


def test_get_active_areas_excludes_areas_of_inactive_town(db_session):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(locale="en", label="Abosto"),
            ],
        ),
    )

    area = create_area(
        db_session,
        neighborhood.id,
        AreaCreate(
            slug="area-01",
            translations=[
                LocationTranslationCreate(locale="en", label="Area 01"),
            ],
        ),
    )

    set_town_status(
        db_session,
        town.id,
        TownStatusUpdate(is_active=False),
    )

    assert area.is_active is True

    with pytest.raises(
        NeighborhoodNotFoundError,
        match="Neighborhood not found.",
    ):
        get_active_areas(db_session, neighborhood.id)


def test_get_available_neighborhoods_returns_neighborhood_with_active_area(
    db_session,
):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(locale="en", label="Abosto"),
            ],
        ),
    )

    create_area(
        db_session,
        neighborhood.id,
        AreaCreate(
            slug="area-01",
            translations=[
                LocationTranslationCreate(locale="en", label="Area 01"),
            ],
        ),
    )

    neighborhoods = get_available_neighborhoods(db_session, town.id)

    assert len(neighborhoods) == 1
    assert neighborhoods[0].id == neighborhood.id
    assert neighborhoods[0].slug == "abosto"
    assert neighborhoods[0].is_active is True
    assert neighborhoods[0].translations[0].label == "Abosto"


def test_get_available_neighborhoods_excludes_neighborhood_without_areas(
    db_session,
):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(locale="en", label="Abosto"),
            ],
        ),
    )

    neighborhoods = get_available_neighborhoods(db_session, town.id)

    assert neighborhood.is_active is True
    assert neighborhoods == []


def test_get_available_neighborhoods_excludes_neighborhood_with_only_inactive_areas(
    db_session,
):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(locale="en", label="Abosto"),
            ],
        ),
    )

    area = create_area(
        db_session,
        neighborhood.id,
        AreaCreate(
            slug="area-01",
            translations=[
                LocationTranslationCreate(locale="en", label="Area 01"),
            ],
        ),
    )

    set_area_status(
        db_session,
        area.id,
        AreaStatusUpdate(is_active=False),
    )

    neighborhoods = get_available_neighborhoods(db_session, town.id)

    assert area.is_active is False
    assert neighborhoods == []


def test_get_available_neighborhoods_excludes_inactive_neighborhood(
    db_session,
):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(locale="en", label="Abosto"),
            ],
        ),
    )

    create_area(
        db_session,
        neighborhood.id,
        AreaCreate(
            slug="area-01",
            translations=[
                LocationTranslationCreate(locale="en", label="Area 01"),
            ],
        ),
    )

    set_neighborhood_status(
        db_session,
        neighborhood.id,
        NeighborhoodStatusUpdate(is_active=False),
    )

    neighborhoods = get_available_neighborhoods(db_session, town.id)

    assert neighborhoods == []


def test_get_available_neighborhoods_excludes_neighborhood_of_inactive_town(
    db_session,
):
    town = create_town(
        db_session,
        TownCreate(
            slug="shashamane",
            translations=[
                LocationTranslationCreate(locale="en", label="Shashamane"),
            ],
        ),
    )

    neighborhood = create_neighborhood(
        db_session,
        town.id,
        NeighborhoodCreate(
            slug="abosto",
            translations=[
                LocationTranslationCreate(locale="en", label="Abosto"),
            ],
        ),
    )

    create_area(
        db_session,
        neighborhood.id,
        AreaCreate(
            slug="area-01",
            translations=[
                LocationTranslationCreate(locale="en", label="Area 01"),
            ],
        ),
    )

    set_town_status(
        db_session,
        town.id,
        TownStatusUpdate(is_active=False),
    )

    with pytest.raises(TownNotFoundError, match="Town not found."):
        get_available_neighborhoods(db_session, town.id)
