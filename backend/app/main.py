from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.catalogue.router import router as catalogue_router
from app.modules.listings.router import router as listings_router
from app.modules.locations.router import router as locations_router
from app.modules.payments.router import router as payments_router
from app.modules.users.profile_router import router as profile_router
from app.modules.users.router import router as users_router

app = FastAPI(
    title="KiraLink API",
    description="API for the KiraLink rental marketplace",
    version="0.1.0",
)

app.include_router(users_router)
app.include_router(profile_router)
app.include_router(catalogue_router)
app.include_router(locations_router)
app.include_router(listings_router)
app.include_router(payments_router)


@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "service": "kira-link-api",
    }


@app.get("/health/ready")
def readiness_check(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail="Database unavailable",
        ) from exc

    return {
        "status": "ok",
        "database": "connected",
    }
