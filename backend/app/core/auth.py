"""FastAPI authentication and role-based authorization dependencies."""

import hmac
from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import AppException
from app.db.session import get_db
from app.models.user import User
from app.services.auth_service import decode_access_token

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def get_current_user(
    request: Request, db: Session = Depends(get_db)
) -> User:
    """Extract and verify JWT from HttpOnly cookie (with CSRF check) or Bearer header."""
    settings: Settings = request.app.state.settings
    auth_header = request.headers.get("Authorization", "")
    token: str | None = None
    used_cookie = False

    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
    elif settings.auth_cookie_name in request.cookies:
        token = request.cookies.get(settings.auth_cookie_name)
        used_cookie = True

    if not token:
        raise AppException(
            message="Authentication is required.",
            code="AUTHENTICATION_REQUIRED",
            status_code=401,
        )

    if used_cookie and request.method.upper() not in _SAFE_METHODS:
        csrf_cookie = request.cookies.get(settings.csrf_cookie_name, "")
        csrf_header = request.headers.get("X-CSRF-Token", "")
        if not csrf_cookie or not csrf_header or not hmac.compare_digest(csrf_cookie, csrf_header):
            raise AppException(
                message="Missing or invalid CSRF token.",
                code="CSRF_VALIDATION_FAILED",
                status_code=403,
            )

    payload = decode_access_token(token, settings)
    try:
        user_id = int(payload["sub"])
        token_version = int(payload.get("tv", -1))
    except (KeyError, TypeError, ValueError) as exc:
        raise AppException(
            message="Invalid authentication token.",
            code="INVALID_TOKEN",
            status_code=401,
        ) from exc

    user = db.get(User, user_id)
    if user is None or user.token_version != token_version:
        raise AppException(
            message="Authentication session is no longer valid.",
            code="INVALID_SESSION",
            status_code=401,
        )
    if not user.is_active:
        raise AppException(
            message="This account has been deactivated.",
            code="ACCOUNT_DISABLED",
            status_code=403,
        )
    return user


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """Enforce single-administrator role on privileged endpoints."""
    if current_user.role != "admin":
        raise AppException(
            message="Administrator privileges are required for this operation.",
            code="ADMIN_REQUIRED",
            status_code=403,
        )
    return current_user
