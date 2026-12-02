"""Health monitoring endpoint for API v1."""

import time
from datetime import datetime, timezone

from fastapi import APIRouter, Request

from app.db.session import check_db_health
from app.schemas.system import DatabaseHealth, HealthResponse

router = APIRouter(tags=["Health"])


@router.get("/health", response_model=HealthResponse, summary="Service health check")
async def get_health(request: Request) -> HealthResponse:
    """Return service health, uptime, and SQLite database status via SQLAlchemy."""
    settings = request.app.state.settings
    start_time: float = request.app.state.start_time
    uptime_seconds = round(max(0.0, time.monotonic() - start_time), 2)

    db_info = check_db_health(request.app.state.db_engine)
    db_health = DatabaseHealth(**db_info)
    overall_status = "healthy" if db_health.status == "connected" else "degraded"

    return HealthResponse(
        status=overall_status,
        service=settings.app_name,
        version=settings.app_version,
        phase=settings.app_phase,
        uptime_seconds=uptime_seconds,
        timestamp=datetime.now(timezone.utc).isoformat(),
        database=db_health,
    )
