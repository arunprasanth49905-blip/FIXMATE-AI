"""Authentication endpoints: register, login, logout, and current session."""

import secrets

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.core.config import Settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import (
    AuthSessionResponse,
    LoginRequest,
    RegisterRequest,
    UserRead,
)
from app.services.auth_service import (
    AuthService,
    auth_rate_limiter,
    create_access_token,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
    if forwarded:
        return forwarded
    return request.client.host if request.client else "unknown"


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> UserRead:
    """Register a regular user account (administrator registration is forbidden)."""
    settings: Settings = request.app.state.settings
    auth_rate_limiter.check(
        f"register:{_client_ip(request)}",
        max_attempts=settings.auth_rate_limit_max_attempts,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )
    user = AuthService.register_user(db, payload)
    return UserRead.model_validate(user)


@router.post("/login", response_model=AuthSessionResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthSessionResponse:
    """Authenticate user or single administrator and issue HttpOnly JWT + CSRF cookies."""
    settings: Settings = request.app.state.settings
    auth_rate_limiter.check(
        f"login:{_client_ip(request)}:{payload.email}",
        max_attempts=settings.auth_rate_limit_max_attempts,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )
    user = AuthService.authenticate_user(db, payload.email, payload.password)
    token, expires_in = create_access_token(user, settings)
    csrf_token = secrets.token_urlsafe(24)
    is_prod = settings.app_env.lower() == "production"

    response.set_cookie(
        key=settings.auth_cookie_name,
        value=token,
        httponly=True,
        secure=is_prod,
        samesite="lax",
        max_age=expires_in if payload.remember_me else None,
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        httponly=False,
        secure=is_prod,
        samesite="lax",
        max_age=expires_in if payload.remember_me else None,
        path="/",
    )
    return AuthSessionResponse(
        user=UserRead.model_validate(user),
        expires_in=expires_in,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Invalidate active sessions for current user and clear auth cookies."""
    settings: Settings = request.app.state.settings
    AuthService.invalidate_user_sessions(db, current_user)
    response.delete_cookie(key=settings.auth_cookie_name, path="/")
    response.delete_cookie(key=settings.csrf_cookie_name, path="/")


@router.get("/me", response_model=UserRead)
async def get_me(current_user: User = Depends(get_current_user)) -> UserRead:
    """Return the currently authenticated user profile."""
    return UserRead.model_validate(current_user)
