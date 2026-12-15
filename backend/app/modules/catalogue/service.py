from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.modules.catalogue.models import (
    CategoryTranslation,
    PropertyCategory,
    PropertyType,
    PropertyTypeTranslation,
)
from app.modules.catalogue.schemas import (
    PropertyCategoryCreate,
    PropertyCategoryStatusUpdate,
    PropertyCategoryUpdate,
    PropertyTypeCreate,
    PropertyTypeStatusUpdate,
    PropertyTypeUpdate,
)


class DuplicateCategorySlugError(Exception):
    pass


class DuplicatePropertyTypeSlugError(Exception):
    pass


class InvalidCategoryError(Exception):
    pass


class CategoryNotFoundError(Exception):
    pass


class PropertyTypeNotFoundError(Exception):
    pass


def get_constraint_name(exc: IntegrityError) -> str | None:
    original_error = exc.orig

    return getattr(
        getattr(original_error, "diag", None),
        "constraint_name",
        None,
    )


def create_category(
    db: Session,
    category_data: PropertyCategoryCreate,
) -> PropertyCategory:

    existing_category = db.scalar(
        select(PropertyCategory).where(PropertyCategory.slug == category_data.slug)
    )

    if existing_category:
        raise DuplicateCategorySlugError("Property category slug already exists.")

    category = PropertyCategory(
        slug=category_data.slug,
        translations=[
            CategoryTranslation(
                locale=translation.locale,
                label=translation.label,
            )
            for translation in category_data.translations
        ],
    )

    db.add(category)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()

        if get_constraint_name(exc) == "uq_property_categories_slug":
            raise DuplicateCategorySlugError(
                "Property category slug already exists."
            ) from exc

        raise

    db.refresh(category)

    return category


def update_category(
    db: Session,
    category_id: UUID,
    category_data: PropertyCategoryUpdate,
) -> PropertyCategory:
    category = db.scalar(
        select(PropertyCategory)
        .where(PropertyCategory.id == category_id)
        .options(selectinload(PropertyCategory.translations))
    )

    if category is None:
        raise CategoryNotFoundError("Category not found.")

    try:
        # Remove old translations first.
        category.translations.clear()
        db.flush()

        # Add the replacement translations.
        category.translations.extend(
            [
                CategoryTranslation(
                    locale=translation.locale,
                    label=translation.label,
                )
                for translation in category_data.translations
            ]
        )

        db.commit()

    except IntegrityError:
        db.rollback()
        raise

    db.refresh(category)

    return category


def set_category_status(
    db: Session,
    category_id: UUID,
    status_data: PropertyCategoryStatusUpdate,
) -> PropertyCategory:
    category = db.get(PropertyCategory, category_id)

    if category is None:
        raise CategoryNotFoundError("Category not found.")

    category.is_active = status_data.is_active

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise

    db.refresh(category)

    return category


def create_property_type(
    db: Session,
    category_id: UUID,
    type_data: PropertyTypeCreate,
) -> PropertyType:
    category = db.scalar(
        select(PropertyCategory).where(
            PropertyCategory.id == category_id,
            PropertyCategory.is_active.is_(True),
        )
    )

    if category is None:
        raise InvalidCategoryError("Category does not exist or is inactive.")

    existing_type = db.scalar(
        select(PropertyType).where(
            PropertyType.category_id == category_id,
            PropertyType.slug == type_data.slug,
        )
    )

    if existing_type:
        raise DuplicatePropertyTypeSlugError(
            "Property type slug already exists in this category."
        )

    property_type = PropertyType(
        category_id=category_id,
        slug=type_data.slug,
        translations=[
            PropertyTypeTranslation(
                locale=translation.locale,
                label=translation.label,
            )
            for translation in type_data.translations
        ],
    )

    db.add(property_type)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if get_constraint_name(exc) == "uq_property_types_category_slug":
            raise DuplicatePropertyTypeSlugError(
                "Property type slug already exists in this category."
            ) from exc

        raise

    db.refresh(property_type)

    return property_type


def update_property_type(
    db: Session,
    category_id: UUID,
    property_type_id: UUID,
    type_data: PropertyTypeUpdate,
) -> PropertyType:
    property_type = db.scalar(
        select(PropertyType)
        .where(
            PropertyType.id == property_type_id,
            PropertyType.category_id == category_id,
        )
        .options(selectinload(PropertyType.translations))
    )

    if property_type is None:
        raise PropertyTypeNotFoundError("Property type not found.")

    try:
        # Remove old translations first.
        property_type.translations.clear()
        db.flush()

        # Add the replacement translations.
        property_type.translations.extend(
            [
                PropertyTypeTranslation(
                    locale=translation.locale,
                    label=translation.label,
                )
                for translation in type_data.translations
            ]
        )

        db.commit()

    except IntegrityError:
        db.rollback()
        raise

    db.refresh(property_type)

    return property_type


def set_property_type_status(
    db: Session,
    category_id: UUID,
    property_type_id: UUID,
    status_data: PropertyTypeStatusUpdate,
) -> PropertyType:
    property_type = db.scalar(
        select(PropertyType).where(
            PropertyType.id == property_type_id,
            PropertyType.category_id == category_id,
        )
    )

    if property_type is None:
        raise PropertyTypeNotFoundError("Property type not found.")

    property_type.is_active = status_data.is_active

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise

    db.refresh(property_type)

    return property_type


def get_active_categories(db: Session) -> list[PropertyCategory]:
    statement = (
        select(PropertyCategory)
        .where(PropertyCategory.is_active.is_(True))
        .options(selectinload(PropertyCategory.translations))
        .order_by(PropertyCategory.slug)
    )

    return list(db.scalars(statement).all())


def get_active_property_types(
    db: Session,
    category_id: UUID,
) -> list[PropertyType]:
    category = db.scalar(
        select(PropertyCategory).where(
            PropertyCategory.id == category_id,
            PropertyCategory.is_active.is_(True),
        )
    )

    if category is None:
        raise CategoryNotFoundError("Category not found.")

    statement = (
        select(PropertyType)
        .where(
            PropertyType.category_id == category_id,
            PropertyType.is_active.is_(True),
        )
        .options(selectinload(PropertyType.translations))
        .order_by(PropertyType.slug)
    )

    return list(db.scalars(statement).all())
