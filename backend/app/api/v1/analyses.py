"""Database-backed CodeAnalysis and BugFinding endpoints for API v1."""

from typing import Optional

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.db.session import get_db
from app.models.user import User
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
    payload: CodeAnalysisCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CodeAnalysisRead:
    """Create a new code analysis record for an authorized project."""
    DomainService.assert_project_access(db, payload.project_id, current_user)
    analysis = DomainService.create_analysis(db, payload)
    return CodeAnalysisRead.model_validate(analysis)


@router.get("", response_model=list[CodeAnalysisRead])
async def list_analyses(
    project_id: Optional[int] = Query(default=None, gt=0),
    only_with_findings: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[CodeAnalysisRead]:
    """List code analyses accessible to the authenticated user."""
    if project_id is not None:
        DomainService.assert_project_access(db, project_id, current_user)
    owner_filter = None if current_user.role == "admin" else current_user.id
    return [
        CodeAnalysisRead.model_validate(a)
        for a in DomainService.list_analyses(
            db,
            project_id=project_id,
            only_with_findings=only_with_findings,
            owner_id=owner_filter,
        )
    ]


@router.get("/{analysis_id}", response_model=CodeAnalysisRead)
async def get_analysis(
    analysis_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CodeAnalysisRead:
    """Retrieve a single code analysis by ID after ownership verification."""
    return CodeAnalysisRead.model_validate(
        DomainService.assert_analysis_access(db, analysis_id, current_user)
    )


@router.patch("/{analysis_id}", response_model=CodeAnalysisRead)
async def update_analysis(
    analysis_id: int,
    payload: CodeAnalysisUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CodeAnalysisRead:
    """Update analysis status or summary metrics after ownership verification."""
    DomainService.assert_analysis_access(db, analysis_id, current_user)
    return CodeAnalysisRead.model_validate(
        DomainService.update_analysis(db, analysis_id, payload)
    )


@router.post(
    "/{analysis_id}/findings",
    response_model=BugFindingRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_finding(
    analysis_id: int,
    payload: BugFindingCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BugFindingRead:
    """Record a bug finding under an authorized code analysis."""
    DomainService.assert_analysis_access(db, analysis_id, current_user)
    finding = DomainService.create_finding(db, analysis_id, payload)
    return DomainService.serialize_finding(finding)


@router.get("/{analysis_id}/findings", response_model=list[BugFindingRead])
async def list_findings(
    analysis_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BugFindingRead]:
    """List bug findings belonging to an authorized code analysis."""
    DomainService.assert_analysis_access(db, analysis_id, current_user)
    return [
        DomainService.serialize_finding(f)
        for f in DomainService.list_findings(db, analysis_id)
    ]
