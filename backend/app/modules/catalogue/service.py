from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.modules.catalogue.models import (
    CategoryTranslation,
    PropertyCategory,
    PropertyFieldDefinition,
    PropertyFieldOption,
    PropertyFieldOptionTranslation,
    PropertyFieldTranslation,
    PropertyType,
    PropertyTypeField,
    PropertyTypeRentalPeriod,
    PropertyTypeTranslation,
)
from app.modules.catalogue.schemas import (
    PropertyCategoryCreate,
    PropertyCategoryStatusUpdate,
    PropertyCategoryUpdate,
    PropertyFieldConfigurationUpdate,
    PropertyFieldCreate,
    PropertyFieldStatusUpdate,
    PropertyTypeCreate,
    PropertyTypeFieldsUpdate,
    PropertyTypeRentalPeriodsUpdate,
    PropertyTypeStatusUpdate,
    PropertyTypeUpdate,
    PublicPropertyTypeFieldResponse,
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


class InvalidRentalPeriodConfigurationError(Exception):
    pass


class PropertyFieldNotFoundError(Exception):
    pass


class DuplicatePropertyFieldKeyError(Exception):
    pass


class InvalidPropertyFieldConfigurationError(Exception):
    pass


class InvalidPropertyTypeFieldsError(Exception):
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
    property_type.rental_periods = [
        PropertyTypeRentalPeriod(
            period=period,
            display_order=order,
            is_active=True,
        )
        for order, period in enumerate(
            ("hourly", "daily", "weekly", "monthly", "yearly")
        )
    ]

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


def get_active_rental_periods(
    db: Session,
    property_type_id: UUID,
) -> list[PropertyTypeRentalPeriod]:
    property_type = db.scalar(
        select(PropertyType)
        .join(PropertyCategory)
        .where(
            PropertyType.id == property_type_id,
            PropertyType.is_active.is_(True),
            PropertyCategory.is_active.is_(True),
        )
    )

    if property_type is None:
        raise PropertyTypeNotFoundError("Property type not found.")

    return list(
        db.scalars(
            select(PropertyTypeRentalPeriod)
            .where(
                PropertyTypeRentalPeriod.property_type_id == property_type_id,
                PropertyTypeRentalPeriod.is_active.is_(True),
            )
            .order_by(
                PropertyTypeRentalPeriod.display_order,
                PropertyTypeRentalPeriod.period,
            )
        ).all()
    )


def update_property_type_rental_periods(
    db: Session,
    property_type_id: UUID,
    config: PropertyTypeRentalPeriodsUpdate,
) -> list[PropertyTypeRentalPeriod]:
    property_type = db.scalar(
        select(PropertyType)
        .where(PropertyType.id == property_type_id)
        .with_for_update()
    )

    if property_type is None:
        raise PropertyTypeNotFoundError("Property type not found.")

    if not any(item.is_active for item in config.periods):
        raise InvalidRentalPeriodConfigurationError(
            "At least one rental period must remain active."
        )

    try:
        existing = {
            item.period: item
            for item in db.scalars(
                select(PropertyTypeRentalPeriod).where(
                    PropertyTypeRentalPeriod.property_type_id == property_type_id
                )
            ).all()
        }

        for item in config.periods:
            rental_period = existing.get(item.period)

            if rental_period is None:
                rental_period = PropertyTypeRentalPeriod(
                    property_type_id=property_type_id,
                    period=item.period,
                )
                db.add(rental_period)

            rental_period.display_order = item.display_order
            rental_period.is_active = item.is_active

        db.commit()

    except Exception:
        db.rollback()
        raise

    return list(
        db.scalars(
            select(PropertyTypeRentalPeriod)
            .where(PropertyTypeRentalPeriod.property_type_id == property_type_id)
            .order_by(
                PropertyTypeRentalPeriod.display_order,
                PropertyTypeRentalPeriod.period,
            )
        ).all()
    )


def _sync_field_translations(existing, supplied, model):
    supplied_by_locale = {item.locale: item for item in supplied}

    for translation in list(existing):
        data = supplied_by_locale.get(translation.locale)

        if data is None:
            existing.remove(translation)
        else:
            translation.label = data.label

    existing_locales = {item.locale for item in existing}

    for locale, data in supplied_by_locale.items():
        if locale not in existing_locales:
            existing.append(model(locale=locale, label=data.label))


def _localized_label(translations, locale: str) -> str:
    labels = {item.locale: item.label for item in translations}

    if locale in labels:
        return labels[locale]

    if "en" in labels:
        return labels["en"]

    return next(iter(labels.values()))


def create_property_field(
    db: Session,
    field_data: PropertyFieldCreate,
) -> PropertyFieldDefinition:
    existing_field = db.scalar(
        select(PropertyFieldDefinition).where(
            PropertyFieldDefinition.key == field_data.key
        )
    )

    if existing_field:
        raise DuplicatePropertyFieldKeyError("Property field key already exists.")

    if field_data.field_type == "boolean" and not all(
        item.is_active for item in field_data.options
    ):
        raise InvalidPropertyFieldConfigurationError(
            "Both boolean options must be active."
        )

    field = PropertyFieldDefinition(
        key=field_data.key,
        field_type=field_data.field_type,
        translations=[
            PropertyFieldTranslation(
                locale=item.locale,
                label=item.label,
            )
            for item in field_data.translations
        ],
        options=[
            PropertyFieldOption(
                value=item.value,
                display_order=item.display_order,
                is_active=item.is_active,
                translations=[
                    PropertyFieldOptionTranslation(
                        locale=translation.locale,
                        label=translation.label,
                    )
                    for translation in item.translations
                ],
            )
            for item in field_data.options
        ],
    )

    db.add(field)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()

        if get_constraint_name(exc) == "uq_property_field_definitions_key":
            raise DuplicatePropertyFieldKeyError(
                "Property field key already exists."
            ) from exc

        raise

    return get_property_field(db, field.id)


def get_property_field(
    db: Session,
    field_id: UUID,
) -> PropertyFieldDefinition:
    field = db.scalar(
        select(PropertyFieldDefinition)
        .where(PropertyFieldDefinition.id == field_id)
        .options(
            selectinload(PropertyFieldDefinition.translations),
            selectinload(PropertyFieldDefinition.options).selectinload(
                PropertyFieldOption.translations
            ),
        )
    )

    if field is None:
        raise PropertyFieldNotFoundError("Property field not found.")

    return field


def list_property_fields(
    db: Session,
) -> list[PropertyFieldDefinition]:
    statement = (
        select(PropertyFieldDefinition)
        .options(
            selectinload(PropertyFieldDefinition.translations),
            selectinload(PropertyFieldDefinition.options).selectinload(
                PropertyFieldOption.translations
            ),
        )
        .order_by(PropertyFieldDefinition.key)
    )

    return list(db.scalars(statement).all())


def update_property_field_status(
    db: Session,
    field_id: UUID,
    status_data: PropertyFieldStatusUpdate,
) -> PropertyFieldDefinition:
    field = db.scalar(
        select(PropertyFieldDefinition)
        .where(PropertyFieldDefinition.id == field_id)
        .with_for_update()
    )

    if field is None:
        raise PropertyFieldNotFoundError("Property field not found.")

    try:
        field.is_active = status_data.is_active
        db.commit()
    except Exception:
        db.rollback()
        raise

    return get_property_field(db, field_id)


def update_property_field_configuration(
    db: Session,
    field_id: UUID,
    config: PropertyFieldConfigurationUpdate,
) -> PropertyFieldDefinition:
    field = db.scalar(
        select(PropertyFieldDefinition)
        .where(PropertyFieldDefinition.id == field_id)
        .options(
            selectinload(PropertyFieldDefinition.translations),
            selectinload(PropertyFieldDefinition.options).selectinload(
                PropertyFieldOption.translations
            ),
        )
        .with_for_update()
    )

    if field is None:
        raise PropertyFieldNotFoundError("Property field not found.")

    option_values = {item.value for item in config.options}

    if field.field_type == "select":
        if not config.options or not any(item.is_active for item in config.options):
            raise InvalidPropertyFieldConfigurationError(
                "At least one option must have at least one active option."
            )
    elif field.field_type == "boolean":
        if option_values != {"true", "false"}:
            raise InvalidPropertyFieldConfigurationError(
                "Boolean fields must define exactly 'true' and 'false' options."
            )
        if not all(item.is_active for item in config.options):
            raise InvalidPropertyFieldConfigurationError(
                "Both boolean options must be active."
            )
    elif config.options:
        raise InvalidPropertyFieldConfigurationError(
            "Only select and boolean fields can have options."
        )

    try:
        _sync_field_translations(
            field.translations,
            config.translations,
            PropertyFieldTranslation,
        )

        supplied_values = {item.value for item in config.options}
        existing_options = {item.value: item for item in field.options}

        for option in field.options:
            if option.value not in supplied_values:
                option.is_active = False

        for option_data in config.options:
            option = existing_options.get(option_data.value)

            if option is None:
                option = PropertyFieldOption(value=option_data.value)
                field.options.append(option)

            option.display_order = option_data.display_order
            option.is_active = option_data.is_active

            _sync_field_translations(
                option.translations,
                option_data.translations,
                PropertyFieldOptionTranslation,
            )

        db.commit()

    except Exception:
        db.rollback()
        raise

    return get_property_field(db, field_id)


def update_property_type_fields(
    db: Session,
    property_type_id: UUID,
    config: PropertyTypeFieldsUpdate,
) -> list[PropertyTypeField]:
    property_type = db.scalar(
        select(PropertyType)
        .where(PropertyType.id == property_type_id)
        .with_for_update()
    )

    if property_type is None:
        raise PropertyTypeNotFoundError("Property type not found.")

    field_ids = {item.field_id for item in config.fields}

    try:
        active_fields = set()

        if field_ids:
            active_fields = set(
                db.scalars(
                    select(PropertyFieldDefinition.id).where(
                        PropertyFieldDefinition.id.in_(field_ids),
                        PropertyFieldDefinition.is_active.is_(True),
                    )
                ).all()
            )

        if active_fields != field_ids:
            raise InvalidPropertyTypeFieldsError(
                "One or more fields do not exist or are inactive."
            )

        existing_assignments = {
            item.field_id: item
            for item in db.scalars(
                select(PropertyTypeField)
                .where(PropertyTypeField.property_type_id == property_type_id)
                .with_for_update()
            ).all()
        }

        for assignment in existing_assignments.values():
            if assignment.field_id not in field_ids:
                assignment.is_active = False

        for item in config.fields:
            assignment = existing_assignments.get(item.field_id)

            if assignment is None:
                assignment = PropertyTypeField(
                    property_type_id=property_type_id,
                    field_id=item.field_id,
                )
                db.add(assignment)

            assignment.is_required = item.is_required
            assignment.display_order = item.display_order
            assignment.is_active = item.is_active

        db.commit()

    except Exception:
        db.rollback()
        raise

    return list(
        db.scalars(
            select(PropertyTypeField)
            .where(PropertyTypeField.property_type_id == property_type_id)
            .options(
                selectinload(PropertyTypeField.field).selectinload(
                    PropertyFieldDefinition.translations
                ),
                selectinload(PropertyTypeField.field)
                .selectinload(PropertyFieldDefinition.options)
                .selectinload(PropertyFieldOption.translations),
            )
            .order_by(
                PropertyTypeField.display_order,
                PropertyTypeField.id,
            )
        ).all()
    )


def get_active_property_type_fields(
    db: Session,
    property_type_id: UUID,
    locale: str,
) -> list[PublicPropertyTypeFieldResponse]:
    property_type = db.scalar(
        select(PropertyType)
        .join(PropertyCategory)
        .where(
            PropertyType.id == property_type_id,
            PropertyType.is_active.is_(True),
            PropertyCategory.is_active.is_(True),
        )
    )

    if property_type is None:
        raise PropertyTypeNotFoundError("Property type not found.")

    assignments = list(
        db.scalars(
            select(PropertyTypeField)
            .join(PropertyFieldDefinition)
            .where(
                PropertyTypeField.property_type_id == property_type_id,
                PropertyTypeField.is_active.is_(True),
                PropertyFieldDefinition.is_active.is_(True),
            )
            .options(
                selectinload(PropertyTypeField.field).selectinload(
                    PropertyFieldDefinition.translations
                ),
                selectinload(PropertyTypeField.field)
                .selectinload(PropertyFieldDefinition.options)
                .selectinload(PropertyFieldOption.translations),
            )
            .order_by(
                PropertyTypeField.display_order,
                PropertyTypeField.id,
            )
        ).all()
    )

    result = []

    for assignment in assignments:
        field = assignment.field

        options = [
            {
                "value": option.value,
                "label": _localized_label(option.translations, locale),
            }
            for option in sorted(
                field.options,
                key=lambda item: (item.display_order, item.value),
            )
            if option.is_active
        ]

        result.append(
            PublicPropertyTypeFieldResponse(
                key=field.key,
                field_type=field.field_type,
                is_required=assignment.is_required,
                display_order=assignment.display_order,
                label=_localized_label(field.translations, locale),
                options=options,
            )
        )

    return result
