"""Database-backed Project and ProjectFile endpoints for API v1."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.domain import (
    ProjectCreate,
    ProjectFileCreate,
    ProjectFileRead,
    ProjectRead,
    ProjectUpdate,
)
from app.services.domain_service import DomainService

router = APIRouter(prefix="/projects", tags=["Projects"])


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
async def create_project(
    payload: ProjectCreate, db: Session = Depends(get_db)
) -> ProjectRead:
    """Register a new project in SQLite."""
    project = DomainService.create_project(db, payload)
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
    project_id: int, payload: ProjectFileCreate, db: Session = Depends(get_db)
) -> ProjectFileRead:
    """Register source-file metadata for a project."""
    pf = DomainService.register_project_file(db, project_id, payload)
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
