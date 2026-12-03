"""Database-backed CodeAnalysis and BugFinding endpoints for API v1."""

from typing import Optional

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.domain import (
    BugFindingCreate,
    BugFindingRead,
    CodeAnalysisCreate,
    CodeAnalysisRead,
    CodeAnalysisUpdate,
)
from app.services.domain_service import DomainService

router = APIRouter(prefix="/analyses", tags=["Code Analyses"])


@router.post("", response_model=CodeAnalysisRead, status_code=status.HTTP_201_CREATED)
async def create_analysis(
    payload: CodeAnalysisCreate, db: Session = Depends(get_db)
) -> CodeAnalysisRead:
    """Create a new code analysis record for a project."""
    analysis = DomainService.create_analysis(db, payload)
    return CodeAnalysisRead.model_validate(analysis)


@router.get("", response_model=list[CodeAnalysisRead])
async def list_analyses(
    project_id: Optional[int] = Query(default=None, gt=0),
    only_with_findings: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[CodeAnalysisRead]:
    """List code analyses, optionally filtered by project_id and non-zero findings."""
    return [
        CodeAnalysisRead.model_validate(a)
        for a in DomainService.list_analyses(
            db, project_id=project_id, only_with_findings=only_with_findings
        )
    ]


@router.get("/{analysis_id}", response_model=CodeAnalysisRead)
async def get_analysis(
    analysis_id: int, db: Session = Depends(get_db)
) -> CodeAnalysisRead:
    """Retrieve a single code analysis by ID."""
    return CodeAnalysisRead.model_validate(DomainService.get_analysis(db, analysis_id))


@router.patch("/{analysis_id}", response_model=CodeAnalysisRead)
async def update_analysis(
    analysis_id: int, payload: CodeAnalysisUpdate, db: Session = Depends(get_db)
) -> CodeAnalysisRead:
    """Update analysis status or summary metrics."""
    return CodeAnalysisRead.model_validate(
        DomainService.update_analysis(db, analysis_id, payload)
    )


@router.post(
    "/{analysis_id}/findings",
    response_model=BugFindingRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_finding(
    analysis_id: int, payload: BugFindingCreate, db: Session = Depends(get_db)
) -> BugFindingRead:
    """Record a bug finding under a code analysis."""
    finding = DomainService.create_finding(db, analysis_id, payload)
    return DomainService.serialize_finding(finding)


@router.get("/{analysis_id}/findings", response_model=list[BugFindingRead])
async def list_findings(
    analysis_id: int, db: Session = Depends(get_db)
) -> list[BugFindingRead]:
    """List bug findings belonging to a code analysis."""
    return [
        DomainService.serialize_finding(f)
        for f in DomainService.list_findings(db, analysis_id)
    ]
