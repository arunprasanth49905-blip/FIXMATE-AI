"""Database-backed BugFinding update, Repair, and RepairHistory endpoints for API v1."""

from typing import Optional

from fastapi import APIRouter, Body, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.domain import (
    BugFindingRead,
    BugFindingUpdate,
    RepairApplyRequest,
    RepairCreate,
    RepairDecisionRequest,
    RepairGenerateRequest,
    RepairHistoryRead,
    RepairPreviewResponse,
    RepairRead,
    RepairRollbackRequest,
    RepairUpdate,
    RepairVerifyResponse,
)
from app.services.domain_service import DomainService
from app.services.gemini_repair_service import GeminiRepairService
from app.services.repair_service import RepairService

router = APIRouter(tags=["Findings & Repairs"])


@router.patch("/findings/{finding_id}", response_model=BugFindingRead)
async def update_finding(
    finding_id: int, payload: BugFindingUpdate, db: Session = Depends(get_db)
) -> BugFindingRead:
    """Update a bug finding's status, severity, or description."""
    return DomainService.serialize_finding(
        DomainService.update_finding(db, finding_id, payload)
    )


@router.post(
    "/findings/{finding_id}/repairs",
    response_model=RepairRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_repair(
    finding_id: int, payload: RepairCreate, db: Session = Depends(get_db)
) -> RepairRead:
    """Create a repair record and initial repair_history entry for a bug finding."""
    return RepairService.serialize_repair(DomainService.create_repair(db, finding_id, payload))


@router.post(
    "/repairs/generate",
    response_model=RepairRead,
    status_code=status.HTTP_201_CREATED,
)
async def generate_repair(
    payload: RepairGenerateRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> RepairRead:
    """Generate an AI-assisted code repair proposal for a persisted BugFinding."""
    gemini_repair = GeminiRepairService(request.app.state.settings)
    repair = await RepairService.generate_repair(
        db,
        payload,
        settings=request.app.state.settings,
        path_security=request.app.state.path_security,
        gemini_repair=gemini_repair,
    )
    return RepairService.serialize_repair(repair)


@router.get("/repairs", response_model=list[RepairRead])
async def list_repairs(
    project_id: Optional[int] = Query(default=None, gt=0),
    file_id: Optional[int] = Query(default=None, gt=0),
    finding_id: Optional[int] = Query(default=None, gt=0),
    approval_status: Optional[str] = Query(default=None),
    application_status: Optional[str] = Query(default=None),
    verification_status: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[RepairRead]:
    """List code repair records with optional filters and pagination."""
    repairs = RepairService.list_repairs(
        db,
        project_id=project_id,
        file_id=file_id,
        finding_id=finding_id,
        approval_status=approval_status,
        application_status=application_status,
        verification_status=verification_status,
        limit=limit,
        offset=offset,
    )
    return [RepairService.serialize_repair(r) for r in repairs]


@router.get("/repairs/{repair_id}", response_model=RepairRead)
async def get_repair(repair_id: int, db: Session = Depends(get_db)) -> RepairRead:
    """Get full details and statuses for a single repair record."""
    return RepairService.serialize_repair(DomainService.get_repair(db, repair_id))


@router.get("/repairs/{repair_id}/preview", response_model=RepairPreviewResponse)
async def preview_repair(repair_id: int, db: Session = Depends(get_db)) -> RepairPreviewResponse:
    """Return original code, proposed code, and unified diff for a repair proposal."""
    return RepairService.get_repair_preview(db, repair_id)


@router.post("/repairs/{repair_id}/approve", response_model=RepairRead)
async def approve_repair(
    repair_id: int,
    payload: Optional[RepairDecisionRequest] = Body(default=None),
    db: Session = Depends(get_db),
) -> RepairRead:
    """Record explicit user approval for a repair proposal."""
    repair = RepairService.approve_repair(db, repair_id, notes=payload.notes if payload else None)
    return RepairService.serialize_repair(repair)


@router.post("/repairs/{repair_id}/reject", response_model=RepairRead)
async def reject_repair(
    repair_id: int,
    payload: Optional[RepairDecisionRequest] = Body(default=None),
    db: Session = Depends(get_db),
) -> RepairRead:
    """Reject a repair proposal without modifying any source files."""
    repair = RepairService.reject_repair(db, repair_id, notes=payload.notes if payload else None)
    return RepairService.serialize_repair(repair)


@router.post("/repairs/{repair_id}/apply", response_model=RepairRead)
async def apply_repair(
    repair_id: int,
    payload: RepairApplyRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> RepairRead:
    """Atomically apply an explicitly approved repair after validating original SHA-256."""
    repair = RepairService.apply_repair(
        db,
        repair_id,
        payload.expected_original_sha256,
        settings=request.app.state.settings,
        path_security=request.app.state.path_security,
    )
    return RepairService.serialize_repair(repair)


@router.post("/repairs/{repair_id}/verify", response_model=RepairVerifyResponse)
async def verify_repair(
    repair_id: int,
    request: Request,
    db: Session = Depends(get_db),
) -> RepairVerifyResponse:
    """Re-run deterministic static analysis on an applied repair and record verification outcome."""
    return RepairService.verify_repair(
        db,
        repair_id,
        settings=request.app.state.settings,
        path_security=request.app.state.path_security,
    )


@router.post("/repairs/{repair_id}/rollback", response_model=RepairRead)
async def rollback_repair(
    repair_id: int,
    payload: RepairRollbackRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> RepairRead:
    """Safely restore the original file version if current disk content matches applied SHA-256."""
    repair = RepairService.rollback_repair(
        db,
        repair_id,
        payload.expected_current_sha256,
        settings=request.app.state.settings,
        path_security=request.app.state.path_security,
        notes=payload.notes,
    )
    return RepairService.serialize_repair(repair)


@router.patch("/repairs/{repair_id}", response_model=RepairRead)
async def update_repair(
    repair_id: int, payload: RepairUpdate, db: Session = Depends(get_db)
) -> RepairRead:
    """Update a repair record and append a repair_history entry on status change."""
    return RepairService.serialize_repair(DomainService.update_repair(db, repair_id, payload))


@router.get("/repairs/{repair_id}/history", response_model=list[RepairHistoryRead])
async def list_repair_history(
    repair_id: int, db: Session = Depends(get_db)
) -> list[RepairHistoryRead]:
    """List audit history entries for a repair."""
    return [
        RepairHistoryRead.model_validate(h)
        for h in DomainService.list_repair_history(db, repair_id)
    ]
