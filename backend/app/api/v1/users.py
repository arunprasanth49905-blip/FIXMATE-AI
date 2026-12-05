"""Authenticated regular-user dashboard summary endpoint."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import UserDashboardResponse
from app.services.domain_service import DomainService

router = APIRouter(prefix="/users", tags=["Users"])


@router.get("/me/dashboard", response_model=UserDashboardResponse)
async def get_my_dashboard(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserDashboardResponse:
    """Return strictly user-scoped project, detection, and repair summary."""
    return DomainService.get_user_dashboard(db, current_user)
