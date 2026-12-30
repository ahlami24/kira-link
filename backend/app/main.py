from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, get_db
from app.core.secrets_check import (
    SecurityConfigurationError,
    verify_security_configuration,
)
from app.modules.catalogue.router import router as catalogue_router
from app.modules.listings.router import router as listings_router
from app.modules.locations.router import router as locations_router
from app.modules.payments.router import router as payments_router
from app.modules.users.mfa_router import router as mfa_router
from app.modules.users.profile_router import router as profile_router
from app.modules.users.router import router as users_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    with SessionLocal() as db:
        verify_security_configuration(db)
    yield


app = FastAPI(
    lifespan=lifespan,
    title="KiraLink API",
    description="API for the KiraLink rental marketplace",
    version="0.1.0",
)


def _scrub(error: dict) -> dict:
    """Keep where and why validation failed, never what was submitted."""
    location = list(error.get("loc", ()))
    if error.get("type") == "extra_forbidden" and location:
        # The unexpected field's name is client input too.
        location[-1] = "<unexpected field>"
    return {"type": error.get("type"), "loc": location, "msg": error.get("msg")}


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    # Matched on the route, not the URL, so a proxy path prefix cannot skip it.
    route_path = getattr(request.scope.get("route"), "path", "")
    if not route_path.startswith("/auth/"):
        return await request_validation_exception_handler(request, exc)

    return JSONResponse(
        status_code=422,
        content={"detail": [_scrub(error) for error in exc.errors()]},
    )


@app.exception_handler(SecurityConfigurationError)
async def security_configuration_handler(
    _request: Request, _exc: SecurityConfigurationError
):
    return JSONResponse(
        status_code=503, content={"detail": "Service temporarily unavailable."}
    )


app.include_router(users_router)
app.include_router(mfa_router)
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
