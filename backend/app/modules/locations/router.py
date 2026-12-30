from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import (
    AdminAuthorizer,
    get_current_admin_for_mutation,
)
from app.modules.locations.schemas import (
    AreaResponse,
    NeighborhoodResponse,
    TownCreate,
    TownResponse,
    TownUpdate,
)
from app.modules.locations.service import (
    DuplicateTownSlugError,
    NeighborhoodNotFoundError,
    TownNotFoundError,
    create_town,
    get_active_areas,
    get_active_towns,
    get_available_neighborhoods,
    update_town,
)

router = APIRouter(
    prefix="/locations",
    tags=["Locations"],
)


@router.get(
    "/towns",
    response_model=list[TownResponse],
)
def list_towns(
    db: Session = Depends(get_db),
):
    return get_active_towns(db)


@router.post(
    "/admin/towns",
    response_model=TownResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_town_endpoint(
    town_data: TownCreate,
    db: Session = Depends(get_db),
    authorize_admin: AdminAuthorizer = Depends(get_current_admin_for_mutation),
):
    authorize_admin()
    try:
        return create_town(db, town_data)
    except DuplicateTownSlugError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.patch(
    "/admin/towns/{town_id}",
    response_model=TownResponse,
)
def update_town_endpoint(
    town_id: UUID,
    town_data: TownUpdate,
    db: Session = Depends(get_db),
    authorize_admin: AdminAuthorizer = Depends(get_current_admin_for_mutation),
):
    authorize_admin()
    try:
        return update_town(db, town_id, town_data)
    except TownNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.get(
    "/towns/{town_id}/neighborhoods",
    response_model=list[NeighborhoodResponse],
)
def list_neighborhoods(
    town_id: UUID,
    db: Session = Depends(get_db),
):
    try:
        return get_available_neighborhoods(db, town_id)
    except TownNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.get(
    "/neighborhoods/{neighborhood_id}/areas",
    response_model=list[AreaResponse],
)
def list_areas(
    neighborhood_id: UUID,
    db: Session = Depends(get_db),
):
    try:
        return get_active_areas(db, neighborhood_id)
    except NeighborhoodNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
