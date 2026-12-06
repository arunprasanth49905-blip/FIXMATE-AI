"""Database-backed Project and ProjectFile endpoints for API v1."""

from typing import Optional

from fastapi import APIRouter, Body, Depends, Request, status
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.domain import (
    AnalyzeProjectRequest,
    BugFindingRead,
    CodeAnalysisRead,
    FileContentResponse,
    FileContentUpdateRequest,
    FileScanResponse,
    FileUploadRequest,
    FileUploadResponse,
    ManagedFileCreateRequest,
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
    payload: ProjectCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectRead:
    """Register a new project in SQLite owned by the authenticated user."""
    project = DomainService.create_project(
        db,
        payload,
        path_security=request.app.state.path_security,
        owner_id=current_user.id,
    )
    return DomainService.serialize_project(db, project)


@router.get("", response_model=list[ProjectRead])
async def list_projects(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ProjectRead]:
    """List projects accessible to the authenticated user."""
    owner_filter = None if current_user.role == "admin" else current_user.id
    return DomainService.list_projects_with_counts(db, owner_id=owner_filter)


@router.get("/{project_id}", response_model=ProjectRead)
async def get_project(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectRead:
    """Retrieve a single project by ID after ownership verification."""
    project = DomainService.assert_project_access(db, project_id, current_user)
    return DomainService.serialize_project(db, project)


@router.patch("/{project_id}", response_model=ProjectRead)
async def update_project(
    project_id: int,
    payload: ProjectUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectRead:
    """Update project metadata or status after ownership verification."""
    DomainService.assert_project_access(db, project_id, current_user)
    project = DomainService.update_project(db, project_id, payload)
    return DomainService.serialize_project(db, project)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    project_id: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Delete a project after ownership verification and remove remote objects."""
    project = DomainService.assert_project_access(db, project_id, current_user)
    storage = getattr(request.app.state, "storage_service", None)
    if storage is not None and storage.is_remote:
        for pf in DomainService.list_project_files(db, project_id):
            storage.delete_object(project.owner_id, project_id, pf.relative_path, strict=True)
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
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectFileRead:
    """Register source-file metadata for a project after ownership and path validation."""
    DomainService.assert_project_access(db, project_id, current_user)
    pf = DomainService.register_project_file(
        db, project_id, payload, path_security=request.app.state.path_security
    )
    return ProjectFileRead.model_validate(pf)


@router.get("/{project_id}/files", response_model=list[ProjectFileRead])
async def list_project_files(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ProjectFileRead]:
    """List active registered source-file metadata for an authorized project."""
    DomainService.assert_project_access(db, project_id, current_user)
    return [
        ProjectFileRead.model_validate(pf)
        for pf in DomainService.list_project_files(db, project_id)
    ]


@router.post(
    "/{project_id}/files/create",
    response_model=ProjectFileRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_managed_file(
    project_id: int,
    payload: ManagedFileCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectFileRead:
    """Create a new source file inside the authorized project's managed workspace."""
    DomainService.assert_project_access(db, project_id, current_user)
    storage = getattr(request.app.state, "storage_service", None)
    pf = DomainService.create_managed_file(
        db,
        project_id,
        payload,
        settings=request.app.state.settings,
        path_security=request.app.state.path_security,
        storage=storage,
    )
    return ProjectFileRead.model_validate(pf)


@router.post(
    "/{project_id}/files/upload",
    response_model=FileUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_managed_files(
    project_id: int,
    payload: FileUploadRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileUploadResponse:
    """Upload validated source files into the authorized project's managed workspace."""
    DomainService.assert_project_access(db, project_id, current_user)
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit():
        max_http_bytes = request.app.state.settings.max_upload_total_bytes * 2
        if int(content_length) > max_http_bytes:
            from app.core.exceptions import AppException

            raise AppException(
                message="Upload request payload exceeds maximum allowed size.",
                code="PAYLOAD_TOO_LARGE",
                status_code=413,
            )

    storage = getattr(request.app.state, "storage_service", None)
    return DomainService.upload_managed_files(
        db,
        project_id,
        payload,
        settings=request.app.state.settings,
        path_security=request.app.state.path_security,
        storage=storage,
    )


@router.get("/{project_id}/files/{file_id}/content", response_model=FileContentResponse)
async def read_project_file_content(
    project_id: int,
    file_id: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileContentResponse:
    """Read UTF-8 content of an active file in the authorized project's managed workspace."""
    project = DomainService.assert_project_access(db, project_id, current_user)
    storage = getattr(request.app.state, "storage_service", None)
    if storage is not None and storage.is_remote:
        pf = DomainService.get_project_file(db, project_id, file_id)
        storage.hydrate_local_workspace(
            db, project, request.app.state.path_security, relative_paths=[pf.relative_path]
        )
    return DomainService.read_project_file_content(
        db,
        project_id,
        file_id,
        settings=request.app.state.settings,
        path_security=request.app.state.path_security,
    )


@router.put("/{project_id}/files/{file_id}/content", response_model=FileContentResponse)
async def update_project_file_content(
    project_id: int,
    file_id: int,
    payload: FileContentUpdateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileContentResponse:
    """Atomically save edited UTF-8 content to an existing managed project file."""
    project = DomainService.assert_project_access(db, project_id, current_user)
    storage = getattr(request.app.state, "storage_service", None)
    if storage is not None and storage.is_remote:
        pf = DomainService.get_project_file(db, project_id, file_id)
        storage.hydrate_local_workspace(
            db, project, request.app.state.path_security, relative_paths=[pf.relative_path]
        )
    return DomainService.update_project_file_content(
        db,
        project_id,
        file_id,
        payload,
        settings=request.app.state.settings,
        path_security=request.app.state.path_security,
        storage=storage,
    )


@router.delete("/{project_id}/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project_file(
    project_id: int,
    file_id: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Delete a managed file from the authorized project workspace."""
    project = DomainService.assert_project_access(db, project_id, current_user)
    storage = getattr(request.app.state, "storage_service", None)
    if storage is not None and storage.is_remote:
        rel_path = DomainService.get_project_file(db, project_id, file_id).relative_path
        storage.delete_object(project.owner_id, project_id, rel_path, strict=True)
    DomainService.delete_project_file(
        db,
        project_id,
        file_id,
        path_security=request.app.state.path_security,
        storage=storage,
    )


@router.post("/{project_id}/scan-files", response_model=FileScanResponse)
async def scan_project_files(
    project_id: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileScanResponse:
    """Safely discover and index supported source files for an authorized project."""
    project = DomainService.assert_project_access(db, project_id, current_user)
    storage = getattr(request.app.state, "storage_service", None)
    if storage is not None and storage.is_remote:
        storage.hydrate_local_workspace(db, project, request.app.state.path_security)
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
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CodeAnalysisRead:
    """Run static and optional Gemini-assisted bug detection on authorized project files."""
    project = DomainService.assert_project_access(db, project_id, current_user)
    storage = getattr(request.app.state, "storage_service", None)
    if storage is not None and storage.is_remote:
        storage.hydrate_local_workspace(db, project, request.app.state.path_security)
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
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BugFindingRead]:
    """List all bug findings across analyses for an authorized project."""
    DomainService.assert_project_access(db, project_id, current_user)
    return [
        DomainService.serialize_finding(f)
        for f in DomainService.list_project_findings(db, project_id)
    ]
