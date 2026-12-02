"""Database-backed Project and ProjectFile endpoints for API v1."""

from typing import Optional

from fastapi import APIRouter, Body, Depends, Request, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.domain import (
    AnalyzeProjectRequest,
    BugFindingRead,
    CodeAnalysisRead,
    FileScanResponse,
    ProjectCreate,
    ProjectFileCreate,
    ProjectFileRead,
    ProjectRead,
    ProjectUpdate,
)
from app.services.code_analysis_service import CodeAnalysisService
from app.services.domain_service import DomainService
from app.services.file_discovery_service import FileDiscoveryService

router = APIRouter(prefix="/projects", tags=["Projects"])


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
async def create_project(
    payload: ProjectCreate, request: Request, db: Session = Depends(get_db)
) -> ProjectRead:
    """Register a new project in SQLite after validating workspace boundaries."""
    project = DomainService.create_project(
        db, payload, path_security=request.app.state.path_security
    )
    return ProjectRead.model_validate(project)


@router.get("", response_model=list[ProjectRead])
async def list_projects(db: Session = Depends(get_db)) -> list[ProjectRead]:
    """List all registered projects."""
    return [ProjectRead.model_validate(p) for p in DomainService.list_projects(db)]


@router.get("/{project_id}", response_model=ProjectRead)
async def get_project(project_id: int, db: Session = Depends(get_db)) -> ProjectRead:
    """Retrieve a single project by ID."""
    return ProjectRead.model_validate(DomainService.get_project(db, project_id))


@router.patch("/{project_id}", response_model=ProjectRead)
async def update_project(
    project_id: int, payload: ProjectUpdate, db: Session = Depends(get_db)
) -> ProjectRead:
    """Update project metadata or status."""
    return ProjectRead.model_validate(DomainService.update_project(db, project_id, payload))


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(project_id: int, db: Session = Depends(get_db)) -> None:
    """Delete a project and cascade-delete its files and analyses."""
    DomainService.delete_project(db, project_id)


@router.post(
    "/{project_id}/files",
    response_model=ProjectFileRead,
    status_code=status.HTTP_201_CREATED,
)
async def register_project_file(
    project_id: int,
    payload: ProjectFileCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> ProjectFileRead:
    """Register source-file metadata for a project after path validation."""
    pf = DomainService.register_project_file(
        db, project_id, payload, path_security=request.app.state.path_security
    )
    return ProjectFileRead.model_validate(pf)


@router.get("/{project_id}/files", response_model=list[ProjectFileRead])
async def list_project_files(
    project_id: int, db: Session = Depends(get_db)
) -> list[ProjectFileRead]:
    """List registered source-file metadata for a project."""
    return [
        ProjectFileRead.model_validate(pf)
        for pf in DomainService.list_project_files(db, project_id)
    ]


@router.post("/{project_id}/scan-files", response_model=FileScanResponse)
async def scan_project_files(
    project_id: int, request: Request, db: Session = Depends(get_db)
) -> FileScanResponse:
    """Safely discover and index supported source files for a project."""
    discovery = FileDiscoveryService(
        request.app.state.settings,
        request.app.state.path_security,
    )
    return discovery.scan_project_files(db, project_id)


@router.post(
    "/{project_id}/analyze",
    response_model=CodeAnalysisRead,
    status_code=status.HTTP_201_CREATED,
)
async def analyze_project(
    project_id: int,
    request: Request,
    payload: Optional[AnalyzeProjectRequest] = Body(default=None),
    db: Session = Depends(get_db),
) -> CodeAnalysisRead:
    """Run static and optional Gemini-assisted bug detection on indexed project files."""
    opts = payload or AnalyzeProjectRequest()
    analyzer = CodeAnalysisService(
        request.app.state.settings,
        request.app.state.path_security,
    )
    analysis = await analyzer.analyze_project(
        db,
        project_id=project_id,
        use_gemini=opts.use_gemini,
        file_ids=opts.file_ids,
    )
    return CodeAnalysisRead.model_validate(analysis)


@router.get("/{project_id}/findings", response_model=list[BugFindingRead])
async def list_project_findings(
    project_id: int, db: Session = Depends(get_db)
) -> list[BugFindingRead]:
    """List all bug findings across analyses for a project."""
    return [
        DomainService.serialize_finding(f)
        for f in DomainService.list_project_findings(db, project_id)
    ]
