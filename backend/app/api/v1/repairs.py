"""Database-backed BugFinding update, Repair, and RepairHistory endpoints for API v1."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.domain import (
    BugFindingRead,
    BugFindingUpdate,
    RepairCreate,
    RepairHistoryRead,
    RepairRead,
    RepairUpdate,
)
from app.services.domain_service import DomainService

router = APIRouter(tags=["Findings & Repairs"])


@router.patch("/findings/{finding_id}", response_model=BugFindingRead)
async def update_finding(
    finding_id: int, payload: BugFindingUpdate, db: Session = Depends(get_db)
) -> BugFindingRead:
    """Update a bug finding's status, severity, or description."""
    return BugFindingRead.model_validate(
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
    return RepairRead.model_validate(DomainService.create_repair(db, finding_id, payload))


@router.get("/repairs", response_model=list[RepairRead])
async def list_repairs(db: Session = Depends(get_db)) -> list[RepairRead]:
    """List all code repair records."""
    return [RepairRead.model_validate(r) for r in DomainService.list_repairs(db)]


@router.patch("/repairs/{repair_id}", response_model=RepairRead)
async def update_repair(
    repair_id: int, payload: RepairUpdate, db: Session = Depends(get_db)
) -> RepairRead:
    """Update a repair record and append a repair_history entry on status change."""
    return RepairRead.model_validate(DomainService.update_repair(db, repair_id, payload))


@router.get("/repairs/{repair_id}/history", response_model=list[RepairHistoryRead])
async def list_repair_history(
    repair_id: int, db: Session = Depends(get_db)
) -> list[RepairHistoryRead]:
    """List audit history entries for a repair."""
    return [
        RepairHistoryRead.model_validate(h)
        for h in DomainService.list_repair_history(db, repair_id)
    ]
