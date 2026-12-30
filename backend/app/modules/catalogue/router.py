from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import (
    AdminAuthorizer,
    get_current_admin,
    get_current_admin_for_mutation,
)
from app.modules.catalogue.schemas import (
    PropertyCategoryCreate,
    PropertyCategoryResponse,
    PropertyCategoryStatusUpdate,
    PropertyCategoryUpdate,
    PropertyFieldConfigurationUpdate,
    PropertyFieldCreate,
    PropertyFieldResponse,
    PropertyFieldStatusUpdate,
    PropertyTypeCreate,
    PropertyTypeFieldResponse,
    PropertyTypeFieldsUpdate,
    PropertyTypeRentalPeriodResponse,
    PropertyTypeRentalPeriodsUpdate,
    PropertyTypeResponse,
    PropertyTypeStatusUpdate,
    PropertyTypeUpdate,
    PublicPropertyTypeFieldResponse,
    SupportedLocale,
)
from app.modules.catalogue.service import (
    CategoryNotFoundError,
    DuplicateCategorySlugError,
    DuplicatePropertyFieldKeyError,
    DuplicatePropertyTypeSlugError,
    InvalidCategoryError,
    InvalidPropertyFieldConfigurationError,
    InvalidPropertyTypeFieldsError,
    InvalidRentalPeriodConfigurationError,
    PropertyFieldNotFoundError,
    PropertyTypeNotFoundError,
    create_category,
    create_property_field,
    create_property_type,
    get_active_categories,
    get_active_property_type_fields,
    get_active_property_types,
    get_active_rental_periods,
    get_property_field,
    list_property_fields,
    set_category_status,
    set_property_type_status,
    update_category,
    update_property_field_configuration,
    update_property_field_status,
    update_property_type,
    update_property_type_fields,
    update_property_type_rental_periods,
)

router = APIRouter(
    prefix="/catalogue",
    tags=["Property Catalogue"],
)


@router.get(
    "/categories",
    response_model=list[PropertyCategoryResponse],
)
def list_categories(
    db: Session = Depends(get_db),
):
    return get_active_categories(db)


@router.get(
    "/categories/{category_id}/types",
    response_model=list[PropertyTypeResponse],
)
def list_property_types(
    category_id: UUID,
    db: Session = Depends(get_db),
):
    try:
        return get_active_property_types(db, category_id)
    except CategoryNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.post(
    "/categories",
    response_model=PropertyCategoryResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_category_endpoint(
    category_data: PropertyCategoryCreate,
    db: Session = Depends(get_db),
    authorize_admin: AdminAuthorizer = Depends(get_current_admin_for_mutation),
):
    authorize_admin()
    try:
        return create_category(db, category_data)
    except DuplicateCategorySlugError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.patch(
    "/categories/{category_id}",
    response_model=PropertyCategoryResponse,
)
def update_category_endpoint(
    category_id: UUID,
    category_data: PropertyCategoryUpdate,
    db: Session = Depends(get_db),
    authorize_admin: AdminAuthorizer = Depends(get_current_admin_for_mutation),
):
    authorize_admin()
    try:
        return update_category(db, category_id, category_data)
    except CategoryNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.patch(
    "/categories/{category_id}/status",
    response_model=PropertyCategoryResponse,
)
def set_category_status_endpoint(
    category_id: UUID,
    status_data: PropertyCategoryStatusUpdate,
    db: Session = Depends(get_db),
    authorize_admin: AdminAuthorizer = Depends(get_current_admin_for_mutation),
):
    authorize_admin()
    try:
        return set_category_status(db, category_id, status_data)
    except CategoryNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.post(
    "/categories/{category_id}/types",
    response_model=PropertyTypeResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_property_type_endpoint(
    category_id: UUID,
    type_data: PropertyTypeCreate,
    db: Session = Depends(get_db),
    authorize_admin: AdminAuthorizer = Depends(get_current_admin_for_mutation),
):
    authorize_admin()
    try:
        return create_property_type(db, category_id, type_data)
    except InvalidCategoryError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except DuplicatePropertyTypeSlugError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.patch(
    "/categories/{category_id}/types/{property_type_id}",
    response_model=PropertyTypeResponse,
)
def update_property_type_endpoint(
    category_id: UUID,
    property_type_id: UUID,
    type_data: PropertyTypeUpdate,
    db: Session = Depends(get_db),
    authorize_admin: AdminAuthorizer = Depends(get_current_admin_for_mutation),
):
    authorize_admin()
    try:
        return update_property_type(
            db,
            category_id,
            property_type_id,
            type_data,
        )
    except PropertyTypeNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.patch(
    "/categories/{category_id}/types/{property_type_id}/status",
    response_model=PropertyTypeResponse,
)
def set_property_type_status_endpoint(
    category_id: UUID,
    property_type_id: UUID,
    status_data: PropertyTypeStatusUpdate,
    db: Session = Depends(get_db),
    authorize_admin: AdminAuthorizer = Depends(get_current_admin_for_mutation),
):
    authorize_admin()
    try:
        return set_property_type_status(
            db,
            category_id,
            property_type_id,
            status_data,
        )
    except PropertyTypeNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.get(
    "/property-types/{property_type_id}/rental-periods",
    response_model=list[PropertyTypeRentalPeriodResponse],
)
def list_property_type_rental_periods(
    property_type_id: UUID,
    db: Session = Depends(get_db),
):
    try:
        return get_active_rental_periods(db, property_type_id)
    except PropertyTypeNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.put(
    "/property-types/{property_type_id}/rental-periods",
    response_model=list[PropertyTypeRentalPeriodResponse],
)
def update_property_type_rental_periods_endpoint(
    property_type_id: UUID,
    config: PropertyTypeRentalPeriodsUpdate,
    db: Session = Depends(get_db),
    authorize_admin: AdminAuthorizer = Depends(get_current_admin_for_mutation),
):
    authorize_admin()
    try:
        return update_property_type_rental_periods(
            db,
            property_type_id,
            config,
        )
    except PropertyTypeNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except InvalidRentalPeriodConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.post(
    "/property-fields",
    response_model=PropertyFieldResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_property_field_endpoint(
    field_data: PropertyFieldCreate,
    db: Session = Depends(get_db),
    authorize_admin: AdminAuthorizer = Depends(get_current_admin_for_mutation),
):
    authorize_admin()
    try:
        return create_property_field(db, field_data)
    except DuplicatePropertyFieldKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except InvalidPropertyFieldConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get(
    "/property-fields",
    response_model=list[PropertyFieldResponse],
)
def list_property_fields_endpoint(
    db: Session = Depends(get_db),
    current_admin=Depends(get_current_admin),
):
    return list_property_fields(db)


@router.get(
    "/property-fields/{field_id}",
    response_model=PropertyFieldResponse,
)
def get_property_field_endpoint(
    field_id: UUID,
    db: Session = Depends(get_db),
    current_admin=Depends(get_current_admin),
):
    try:
        return get_property_field(db, field_id)
    except PropertyFieldNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.put(
    "/property-fields/{field_id}/configuration",
    response_model=PropertyFieldResponse,
)
def update_property_field_configuration_endpoint(
    field_id: UUID,
    config: PropertyFieldConfigurationUpdate,
    db: Session = Depends(get_db),
    authorize_admin: AdminAuthorizer = Depends(get_current_admin_for_mutation),
):
    authorize_admin()
    try:
        return update_property_field_configuration(db, field_id, config)
    except PropertyFieldNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except InvalidPropertyFieldConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.patch(
    "/property-fields/{field_id}/status",
    response_model=PropertyFieldResponse,
)
def update_property_field_status_endpoint(
    field_id: UUID,
    status_data: PropertyFieldStatusUpdate,
    db: Session = Depends(get_db),
    authorize_admin: AdminAuthorizer = Depends(get_current_admin_for_mutation),
):
    authorize_admin()
    try:
        return update_property_field_status(db, field_id, status_data)
    except PropertyFieldNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.put(
    "/property-types/{property_type_id}/fields",
    response_model=list[PropertyTypeFieldResponse],
)
def update_property_type_fields_endpoint(
    property_type_id: UUID,
    config: PropertyTypeFieldsUpdate,
    db: Session = Depends(get_db),
    authorize_admin: AdminAuthorizer = Depends(get_current_admin_for_mutation),
):
    authorize_admin()
    try:
        return update_property_type_fields(db, property_type_id, config)
    except PropertyTypeNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except InvalidPropertyTypeFieldsError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get(
    "/property-types/{property_type_id}/fields",
    response_model=list[PublicPropertyTypeFieldResponse],
)
def list_active_property_type_fields_endpoint(
    property_type_id: UUID,
    locale: SupportedLocale = "en",
    db: Session = Depends(get_db),
):
    try:
        return get_active_property_type_fields(db, property_type_id, locale)
    except PropertyTypeNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
