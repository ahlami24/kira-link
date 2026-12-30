"""Administrator MFA routes.

Any valid session may call these; the service requires an active administrator.
Central enforcement of MFA on admin routes is not part of this module.
"""

from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import get_current_auth_session
from app.modules.users import mfa_service
from app.modules.users.mfa_schemas import (
    EnrollmentConfirmRequest,
    EnrollmentStartRequest,
    EnrollmentStartResponse,
    TotpCodeRequest,
)
from app.modules.users.models import AuthSession
from app.modules.users.rate_limit import RateLimitedError
from app.modules.users.schemas import TokenResponse

router = APIRouter(prefix="/auth/mfa", tags=["Administrator MFA"])


def _call(response: Response, operation: Callable):
    # Responses carry a TOTP secret or tokens.
    response.headers["Cache-Control"] = "no-store"
    try:
        return operation()
    except mfa_service.MfaSessionError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from None
    except mfa_service.MfaDeniedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from None
    except mfa_service.InvalidTotpCodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from None
    except RateLimitedError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Retry-After": str(exc.retry_after)},
        ) from None


@router.post("/enroll/start", response_model=EnrollmentStartResponse)
def enroll_start(
    data: EnrollmentStartRequest,
    request: Request,
    response: Response,
    auth_session: AuthSession = Depends(get_current_auth_session),
    db: Session = Depends(get_db),
):
    uri, expires_at = _call(
        response,
        lambda: mfa_service.start_enrollment(
            db,
            user_id=auth_session.user_id,
            session_id=auth_session.id,
            password=data.password.get_secret_value(),
            grant_token=data.grant.get_secret_value(),
            source=request.client.host if request.client else None,
        ),
    )
    return EnrollmentStartResponse(provisioning_uri=uri, expires_at=expires_at)


@router.post("/enroll/confirm", response_model=TokenResponse)
def enroll_confirm(
    data: EnrollmentConfirmRequest,
    response: Response,
    auth_session: AuthSession = Depends(get_current_auth_session),
    db: Session = Depends(get_db),
):
    tokens = _call(
        response,
        lambda: mfa_service.confirm_enrollment(
            db,
            user_id=auth_session.user_id,
            session_id=auth_session.id,
            grant_token=data.grant.get_secret_value(),
            code=data.code.get_secret_value(),
        ),
    )
    return {**tokens, "token_type": "bearer"}


@router.post("/verify", response_model=TokenResponse)
def verify(
    data: TotpCodeRequest,
    response: Response,
    auth_session: AuthSession = Depends(get_current_auth_session),
    db: Session = Depends(get_db),
):
    tokens = _call(
        response,
        lambda: mfa_service.verify_totp(
            db,
            user_id=auth_session.user_id,
            session_id=auth_session.id,
            code=data.code.get_secret_value(),
        ),
    )
    return {**tokens, "token_type": "bearer"}
