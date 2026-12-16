from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.locations.schemas import (
    AreaResponse,
    NeighborhoodResponse,
    TownResponse,
)
from app.modules.locations.service import (
    NeighborhoodNotFoundError,
    TownNotFoundError,
    get_active_areas,
    get_active_towns,
    get_available_neighborhoods,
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
