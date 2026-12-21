from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.modules.locations.models import (
    Area,
    AreaTranslation,
    Neighborhood,
    NeighborhoodTranslation,
    Town,
    TownTranslation,
)
from app.modules.locations.schemas import (
    AreaCreate,
    AreaStatusUpdate,
    AreaUpdate,
    NeighborhoodCreate,
    NeighborhoodStatusUpdate,
    NeighborhoodUpdate,
    TownCreate,
    TownStatusUpdate,
    TownUpdate,
)


class DuplicateTownSlugError(Exception):
    pass


class DuplicateNeighborhoodSlugError(Exception):
    pass


class DuplicateAreaSlugError(Exception):
    pass


class TownNotFoundError(Exception):
    pass


class NeighborhoodNotFoundError(Exception):
    pass


class AreaNotFoundError(Exception):
    pass


class InvalidTownError(Exception):
    pass


class InvalidNeighborhoodError(Exception):
    pass


def get_constraint_name(exc: IntegrityError) -> str | None:
    original_error = exc.orig

    return getattr(
        getattr(original_error, "diag", None),
        "constraint_name",
        None,
    )


def create_town(
    db: Session,
    town_data: TownCreate,
) -> Town:
    existing_town = db.scalar(select(Town).where(Town.slug == town_data.slug))

    if existing_town:
        raise DuplicateTownSlugError("Town slug already exists.")

    town = Town(
        slug=town_data.slug,
        primary_language=town_data.primary_language,
        translations=[
            TownTranslation(
                locale=translation.locale,
                label=translation.label,
            )
            for translation in town_data.translations
        ],
    )

    db.add(town)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()

        if get_constraint_name(exc) == "uq_towns_slug":
            raise DuplicateTownSlugError("Town slug already exists.") from exc

        raise

    db.refresh(town)

    return town


def update_town(
    db: Session,
    town_id: UUID,
    town_data: TownUpdate,
) -> Town:
    town = db.scalar(
        select(Town).where(Town.id == town_id).options(selectinload(Town.translations))
    )

    if town is None:
        raise TownNotFoundError("Town not found.")

    if town_data.primary_language is not None:
        town.primary_language = town_data.primary_language

    if town_data.translations is not None:
        town.translations.clear()
        db.flush()

        town.translations.extend(
            [
                TownTranslation(
                    locale=translation.locale,
                    label=translation.label,
                )
                for translation in town_data.translations
            ]
        )

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise

    db.refresh(town)

    return town


def set_town_status(
    db: Session,
    town_id: UUID,
    status_data: TownStatusUpdate,
) -> Town:
    town = db.get(Town, town_id)

    if town is None:
        raise TownNotFoundError("Town not found.")

    town.is_active = status_data.is_active

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise

    db.refresh(town)

    return town


def get_active_towns(db: Session) -> list[Town]:
    return list(
        db.scalars(
            select(Town)
            .where(Town.is_active.is_(True))
            .options(selectinload(Town.translations))
            .order_by(Town.slug)
        ).all()
    )


def create_neighborhood(
    db: Session,
    town_id: UUID,
    neighborhood_data: NeighborhoodCreate,
) -> Neighborhood:
    town = db.get(Town, town_id)

    if town is None or not town.is_active:
        raise InvalidTownError("Town not found or inactive.")

    existing_neighborhood = db.scalar(
        select(Neighborhood).where(
            Neighborhood.town_id == town_id,
            Neighborhood.slug == neighborhood_data.slug,
        )
    )

    if existing_neighborhood:
        raise DuplicateNeighborhoodSlugError(
            "Neighborhood slug already exists in this town."
        )

    neighborhood = Neighborhood(
        town_id=town_id,
        slug=neighborhood_data.slug,
        translations=[
            NeighborhoodTranslation(
                locale=translation.locale,
                label=translation.label,
            )
            for translation in neighborhood_data.translations
        ],
    )

    db.add(neighborhood)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()

        if get_constraint_name(exc) == "uq_neighborhoods_town_slug":
            raise DuplicateNeighborhoodSlugError(
                "Neighborhood slug already exists in this town."
            ) from exc

        raise

    db.refresh(neighborhood)

    return neighborhood


def update_neighborhood(
    db: Session,
    neighborhood_id: UUID,
    neighborhood_data: NeighborhoodUpdate,
) -> Neighborhood:
    neighborhood = db.scalar(
        select(Neighborhood)
        .where(Neighborhood.id == neighborhood_id)
        .options(selectinload(Neighborhood.translations))
    )

    if neighborhood is None:
        raise NeighborhoodNotFoundError("Neighborhood not found.")

    neighborhood.translations.clear()
    db.flush()

    neighborhood.translations.extend(
        [
            NeighborhoodTranslation(
                locale=translation.locale,
                label=translation.label,
            )
            for translation in neighborhood_data.translations
        ]
    )

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise

    db.refresh(neighborhood)

    return neighborhood


def set_neighborhood_status(
    db: Session,
    neighborhood_id: UUID,
    status_data: NeighborhoodStatusUpdate,
) -> Neighborhood:
    neighborhood = db.get(Neighborhood, neighborhood_id)

    if neighborhood is None:
        raise NeighborhoodNotFoundError("Neighborhood not found.")

    neighborhood.is_active = status_data.is_active

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise

    db.refresh(neighborhood)

    return neighborhood


def get_available_neighborhoods(
    db: Session,
    town_id: UUID,
) -> list[Neighborhood]:
    town = db.scalar(
        select(Town).where(
            Town.id == town_id,
            Town.is_active.is_(True),
        )
    )

    if town is None:
        raise TownNotFoundError("Town not found.")

    active_area_exists = (
        select(Area.id)
        .where(
            Area.neighborhood_id == Neighborhood.id,
            Area.is_active.is_(True),
        )
        .exists()
    )

    return list(
        db.scalars(
            select(Neighborhood)
            .join(Town, Neighborhood.town_id == Town.id)
            .where(
                Neighborhood.town_id == town_id,
                Neighborhood.is_active.is_(True),
                Town.is_active.is_(True),
                active_area_exists,
            )
            .options(selectinload(Neighborhood.translations))
            .order_by(Neighborhood.slug)
        ).all()
    )


def create_area(
    db: Session,
    neighborhood_id: UUID,
    area_data: AreaCreate,
) -> Area:
    neighborhood = db.scalar(
        select(Neighborhood)
        .join(Town, Neighborhood.town_id == Town.id)
        .where(
            Neighborhood.id == neighborhood_id,
            Neighborhood.is_active.is_(True),
            Town.is_active.is_(True),
        )
    )

    if neighborhood is None:
        raise InvalidNeighborhoodError(
            "Neighborhood not found or inactive, or its town is inactive."
        )

    existing_area = db.scalar(
        select(Area).where(
            Area.neighborhood_id == neighborhood_id,
            Area.slug == area_data.slug,
        )
    )

    if existing_area:
        raise DuplicateAreaSlugError("Area slug already exists in this neighborhood.")

    area = Area(
        neighborhood_id=neighborhood_id,
        slug=area_data.slug,
        translations=[
            AreaTranslation(
                locale=translation.locale,
                label=translation.label,
            )
            for translation in area_data.translations
        ],
    )

    db.add(area)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()

        if get_constraint_name(exc) == "uq_areas_neighborhood_slug":
            raise DuplicateAreaSlugError(
                "Area slug already exists in this neighborhood."
            ) from exc

        raise

    db.refresh(area)

    return area


def update_area(
    db: Session,
    area_id: UUID,
    area_data: AreaUpdate,
) -> Area:
    area = db.scalar(
        select(Area).where(Area.id == area_id).options(selectinload(Area.translations))
    )

    if area is None:
        raise AreaNotFoundError("Area not found.")

    area.translations.clear()
    db.flush()

    area.translations.extend(
        [
            AreaTranslation(
                locale=translation.locale,
                label=translation.label,
            )
            for translation in area_data.translations
        ]
    )

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise

    db.refresh(area)

    return area


def set_area_status(
    db: Session,
    area_id: UUID,
    status_data: AreaStatusUpdate,
) -> Area:
    area = db.get(Area, area_id)

    if area is None:
        raise AreaNotFoundError("Area not found.")

    area.is_active = status_data.is_active

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise

    db.refresh(area)

    return area


def get_active_areas(
    db: Session,
    neighborhood_id: UUID,
) -> list[Area]:
    neighborhood = db.scalar(
        select(Neighborhood)
        .join(Town, Neighborhood.town_id == Town.id)
        .where(
            Neighborhood.id == neighborhood_id,
            Neighborhood.is_active.is_(True),
            Town.is_active.is_(True),
        )
    )

    if neighborhood is None:
        raise NeighborhoodNotFoundError("Neighborhood not found.")

    return list(
        db.scalars(
            select(Area)
            .where(
                Area.neighborhood_id == neighborhood_id,
                Area.is_active.is_(True),
            )
            .options(selectinload(Area.translations))
            .order_by(Area.slug)
        ).all()
    )
