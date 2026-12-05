"""Administrator-only user management endpoints."""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import require_admin
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import AdminUserRead, AdminUserStatusUpdate
from app.services.auth_service import AuthService

router = APIRouter(prefix="/admin", tags=["Administration"])


@router.get("/users", response_model=list[AdminUserRead])
async def list_users(
    q: Optional[str] = Query(default=None, max_length=150),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[AdminUserRead]:
    """List registered accounts with project counts (administrator only)."""
    return AuthService.list_users_for_admin(db, q=q)


@router.patch("/users/{user_id}/status", response_model=AdminUserRead)
async def update_user_status(
    user_id: int,
    payload: AdminUserStatusUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminUserRead:
    """Activate or deactivate a regular user account (administrator protected)."""
    return AuthService.update_user_status_for_admin(
        db,
        target_user_id=user_id,
        is_active=payload.is_active,
        acting_admin=admin,
    )
