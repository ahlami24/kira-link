from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import get_current_admin
from app.modules.catalogue.schemas import (
    PropertyCategoryCreate,
    PropertyCategoryResponse,
    PropertyCategoryStatusUpdate,
    PropertyCategoryUpdate,
    PropertyTypeCreate,
    PropertyTypeRentalPeriodResponse,
    PropertyTypeRentalPeriodsUpdate,
    PropertyTypeResponse,
    PropertyTypeStatusUpdate,
    PropertyTypeUpdate,
)
from app.modules.catalogue.service import (
    CategoryNotFoundError,
    DuplicateCategorySlugError,
    DuplicatePropertyTypeSlugError,
    InvalidCategoryError,
    InvalidRentalPeriodConfigurationError,
    PropertyTypeNotFoundError,
    create_category,
    create_property_type,
    get_active_categories,
    get_active_property_types,
    get_active_rental_periods,
    set_category_status,
    set_property_type_status,
    update_category,
    update_property_type,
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
    current_admin=Depends(get_current_admin),
):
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
    current_admin=Depends(get_current_admin),
):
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
    current_admin=Depends(get_current_admin),
):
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
    current_admin=Depends(get_current_admin),
):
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
    current_admin=Depends(get_current_admin),
):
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
    current_admin=Depends(get_current_admin),
):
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
    current_admin=Depends(get_current_admin),
):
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
