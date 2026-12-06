"""Database-backed service layer for Phase 2 domain entities."""

from datetime import datetime, timezone
import hashlib
import re
import shutil
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Optional

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import AppException
from app.models.bug_finding import BugFinding
from app.models.code_analysis import CodeAnalysis
from app.models.project import Project
from app.models.project_file import ProjectFile
from app.models.repair import Repair
from app.models.repair_history import RepairHistory
from app.models.user import User
from app.schemas.auth import UserDashboardResponse, UserRead
from app.schemas.domain import (
    BugFindingCreate,
    BugFindingRead,
    BugFindingUpdate,
    CodeAnalysisCreate,
    CodeAnalysisRead,
    CodeAnalysisUpdate,
    DashboardOverviewResponse,
    FileContentResponse,
    FileContentUpdateRequest,
    FileUploadRequest,
    FileUploadResponse,
    ManagedFileCreateRequest,
    ProjectCreate,
    ProjectFileCreate,
    ProjectFileRead,
    ProjectRead,
    ProjectUpdate,
    RepairCreate,
    RepairUpdate,
)
from app.services.path_security import PathSecurityService

if TYPE_CHECKING:
    from app.services.storage_service import StorageService


def _commit_or_raise(db: Session, duplicate_message: str = "Record already exists.") -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppException(
            message=duplicate_message,
            code="CONFLICT",
            status_code=409,
        ) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        raise AppException(
            message="Database operation failed.",
            code="DATABASE_ERROR",
            status_code=500,
        ) from exc


class DomainService:
    """Service methods encapsulating SQLAlchemy 2.0 CRUD and transaction logic."""

    @staticmethod
    def create_project(
        db: Session,
        payload: ProjectCreate,
        path_security: Optional[PathSecurityService] = None,
        owner_id: Optional[int] = None,
    ) -> Project:
        if owner_id is None:
            admin = db.scalar(select(User).where(User.role == "admin"))
            if admin is None:
                raise AppException(
                    message="Authenticated project owner is required.",
                    code="OWNER_REQUIRED",
                    status_code=401,
                )
            owner_id = admin.id
        raw_root = payload.root_path.strip() if payload.root_path else ""
        created_managed_dir: Optional[Path] = None
        if raw_root:
            if path_security is not None:
                canonical_root = path_security.validate_project_root(raw_root)
                root_path_value = str(canonical_root)
            else:
                root_path_value = raw_root
        else:
            if path_security is None:
                raise AppException(
                    message="PathSecurityService is required to allocate a managed workspace.",
                    code="WORKSPACE_NOT_CONFIGURED",
                    status_code=500,
                )
            canonical_root = path_security.create_managed_workspace(payload.name)
            created_managed_dir = canonical_root
            root_path_value = str(canonical_root)

        project = Project(
            owner_id=owner_id,
            name=payload.name.strip(),
            root_path=root_path_value,
            repository_url=payload.repository_url.strip() if payload.repository_url else None,
            language=payload.language.strip() if payload.language else None,
            description=payload.description,
        )
        db.add(project)
        try:
            _commit_or_raise(
                db,
                duplicate_message="A project with this name or root_path already exists.",
            )
        except Exception:
            if created_managed_dir is not None and created_managed_dir.exists():
                shutil.rmtree(created_managed_dir, ignore_errors=True)
            raise
        db.refresh(project)
        return project

    @staticmethod
    def serialize_project(db: Session, project: Project) -> ProjectRead:
        file_count = (
            db.scalar(
                select(func.count())
                .select_from(ProjectFile)
                .where(ProjectFile.project_id == project.id, ProjectFile.status == "active")
            )
            or 0
        )
        return ProjectRead(
            id=project.id,
            name=project.name,
            root_path=project.root_path,
            repository_url=project.repository_url,
            language=project.language,
            description=project.description,
            status=project.status,
            file_count=file_count,
            created_at=project.created_at,
            updated_at=project.updated_at,
        )

    @staticmethod
    def list_projects_with_counts(
        db: Session, *, owner_id: Optional[int] = None
    ) -> list[ProjectRead]:
        projects = DomainService.list_projects(db, owner_id=owner_id)
        counts_rows = db.execute(
            select(ProjectFile.project_id, func.count())
            .where(ProjectFile.status == "active")
            .group_by(ProjectFile.project_id)
        ).all()
        counts_map = {pid: cnt for pid, cnt in counts_rows}
        return [
            ProjectRead(
                id=p.id,
                name=p.name,
                root_path=p.root_path,
                repository_url=p.repository_url,
                language=p.language,
                description=p.description,
                status=p.status,
                file_count=counts_map.get(p.id, 0),
                created_at=p.created_at,
                updated_at=p.updated_at,
            )
            for p in projects
        ]

    @staticmethod
    def list_projects(db: Session, *, owner_id: Optional[int] = None) -> list[Project]:
        stmt = select(Project)
        if owner_id is not None:
            stmt = stmt.where(Project.owner_id == owner_id)
        stmt = stmt.order_by(Project.created_at.desc(), Project.id.desc())
        return list(db.scalars(stmt).all())

    @staticmethod
    def get_project(db: Session, project_id: int) -> Project:
        project = db.get(Project, project_id)
        if project is None:
            raise AppException(
                message=f"Project {project_id} not found.",
                code="NOT_FOUND",
                status_code=404,
            )
        return project

    @staticmethod
    def assert_project_access(db: Session, project_id: int, current_user: User) -> Project:
        project = DomainService.get_project(db, project_id)
        if current_user.role != "admin" and project.owner_id != current_user.id:
            raise AppException(
                message="You do not have permission to access this project.",
                code="FORBIDDEN",
                status_code=403,
            )
        return project

    @staticmethod
    def assert_analysis_access(
        db: Session, analysis_id: int, current_user: User
    ) -> CodeAnalysis:
        analysis = DomainService.get_analysis(db, analysis_id)
        DomainService.assert_project_access(db, analysis.project_id, current_user)
        return analysis

    @staticmethod
    def assert_finding_access(
        db: Session, finding_id: int, current_user: User
    ) -> BugFinding:
        finding = DomainService.get_finding(db, finding_id)
        analysis = DomainService.get_analysis(db, finding.analysis_id)
        DomainService.assert_project_access(db, analysis.project_id, current_user)
        return finding

    @staticmethod
    def assert_repair_access(db: Session, repair_id: int, current_user: User) -> Repair:
        repair = DomainService.get_repair(db, repair_id)
        project_id = repair.project_id
        if project_id is None and repair.bug_finding is not None:
            analysis = DomainService.get_analysis(db, repair.bug_finding.analysis_id)
            project_id = analysis.project_id
        if project_id is None:
            if current_user.role != "admin":
                raise AppException(
                    message="You do not have permission to access this repair.",
                    code="FORBIDDEN",
                    status_code=403,
                )
            return repair
        DomainService.assert_project_access(db, project_id, current_user)
        return repair

    @staticmethod
    def update_project(db: Session, project_id: int, payload: ProjectUpdate) -> Project:
        project = DomainService.get_project(db, project_id)
        if payload.name is not None:
            project.name = payload.name.strip()
        if payload.repository_url is not None:
            project.repository_url = payload.repository_url.strip() or None
        if payload.language is not None:
            project.language = payload.language.strip() or None
        if payload.description is not None:
            project.description = payload.description
        if payload.status is not None:
            project.status = payload.status
        _commit_or_raise(db, duplicate_message="Project name conflicts with an existing project.")
        db.refresh(project)
        return project

    @staticmethod
    def delete_project(db: Session, project_id: int) -> None:
        project = DomainService.get_project(db, project_id)
        db.delete(project)
        _commit_or_raise(db)

    @staticmethod
    def register_project_file(
        db: Session,
        project_id: int,
        payload: ProjectFileCreate,
        path_security: Optional[PathSecurityService] = None,
    ) -> ProjectFile:
        DomainService.get_project(db, project_id)
        rel_path_value = payload.relative_path.strip()
        if path_security is not None:
            rel_path_value = path_security.validate_relative_path(rel_path_value)
            if path_security.is_protected_file(rel_path_value):
                raise AppException(
                    message="Registering protected or sensitive files is forbidden.",
                    code="PROTECTED_PATH_FORBIDDEN",
                    status_code=403,
                )

        project_file = ProjectFile(
            project_id=project_id,
            relative_path=rel_path_value,
            language=payload.language.strip() if payload.language else None,
            size_bytes=payload.size_bytes,
            sha256_hash=payload.sha256_hash,
        )
        db.add(project_file)
        _commit_or_raise(
            db,
            duplicate_message="This relative_path is already registered for the project.",
        )
        db.refresh(project_file)
        return project_file

    @staticmethod
    def list_project_files(db: Session, project_id: int) -> list[ProjectFile]:
        DomainService.get_project(db, project_id)
        stmt = (
            select(ProjectFile)
            .where(ProjectFile.project_id == project_id)
            .order_by(ProjectFile.relative_path.asc())
        )
        return list(db.scalars(stmt).all())

    @staticmethod
    def _upsert_managed_file_record(
        db: Session,
        project_id: int,
        rel_path: str,
        raw_bytes: bytes,
        path_security: PathSecurityService,
    ) -> ProjectFile:
        now = datetime.now(timezone.utc)
        posix = PurePosixPath(rel_path)
        sha256 = hashlib.sha256(raw_bytes).hexdigest()
        language = path_security.get_managed_file_language(rel_path)

        existing = db.scalar(
            select(ProjectFile).where(
                ProjectFile.project_id == project_id,
                ProjectFile.relative_path == rel_path,
            )
        )
        if existing is not None:
            existing.file_name = posix.name
            existing.extension = posix.suffix.lower()
            existing.language = language
            existing.size_bytes = len(raw_bytes)
            existing.sha256_hash = sha256
            existing.last_modified_at = now
            existing.indexed_at = now
            existing.status = "active"
            return existing

        pf = ProjectFile(
            project_id=project_id,
            relative_path=rel_path,
            file_name=posix.name,
            extension=posix.suffix.lower(),
            language=language,
            size_bytes=len(raw_bytes),
            sha256_hash=sha256,
            last_modified_at=now,
            indexed_at=now,
            status="active",
        )
        db.add(pf)
        return pf

    @staticmethod
    def create_managed_file(
        db: Session,
        project_id: int,
        payload: ManagedFileCreateRequest,
        settings: Settings,
        path_security: PathSecurityService,
        storage: Optional["StorageService"] = None,
    ) -> ProjectFile:
        project = DomainService.get_project(db, project_id)
        project_root = (
            path_security.ensure_managed_project_root(project.root_path)
            if storage is not None and storage.is_remote
            else path_security.validate_project_root(project.root_path)
        )
        safe_rel = path_security.validate_relative_path(payload.relative_path)
        raw_bytes = payload.content.encode("utf-8")

        created_file = path_security.safe_write_new_file(
            project_root,
            safe_rel,
            raw_bytes,
            settings.max_file_size_bytes,
        )

        pf = DomainService._upsert_managed_file_record(
            db, project_id, safe_rel, raw_bytes, path_security
        )
        project.updated_at = datetime.now(timezone.utc)
        if storage is not None and storage.is_remote:
            try:
                storage.upload_bytes(project.owner_id, project_id, safe_rel, raw_bytes)
            except Exception:
                db.rollback()
                try:
                    created_file.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
        try:
            _commit_or_raise(db, duplicate_message=f"File '{safe_rel}' already exists.")
        except Exception:
            if storage is not None and storage.is_remote:
                storage.delete_object(project.owner_id, project_id, safe_rel, strict=False)
            try:
                created_file.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        db.refresh(pf)
        return pf

    @staticmethod
    def upload_managed_files(
        db: Session,
        project_id: int,
        payload: FileUploadRequest,
        settings: Settings,
        path_security: PathSecurityService,
        storage: Optional["StorageService"] = None,
    ) -> FileUploadResponse:
        if len(payload.files) > settings.max_upload_files:
            raise AppException(
                message=f"Too many files in upload batch (max {settings.max_upload_files}).",
                code="UPLOAD_TOO_MANY_FILES",
                status_code=400,
            )

        total_utf8_bytes = sum(len(item.content.encode("utf-8")) for item in payload.files)
        if total_utf8_bytes > settings.max_upload_total_bytes:
            raise AppException(
                message=f"Aggregate upload size ({total_utf8_bytes} bytes) exceeds maximum of {settings.max_upload_total_bytes} bytes.",
                code="UPLOAD_TOO_LARGE",
                status_code=400,
            )

        project = DomainService.get_project(db, project_id)
        project_root = (
            path_security.ensure_managed_project_root(project.root_path)
            if storage is not None and storage.is_remote
            else path_security.validate_project_root(project.root_path)
        )

        created_records: list[ProjectFile] = []
        created_paths: list[Path] = []
        staged_uploads: list[tuple[str, bytes]] = []
        errors: list[str] = []
        skipped = 0

        for item in payload.files:
            try:
                safe_rel = path_security.validate_relative_path(item.relative_path)
                raw_bytes = item.content.encode("utf-8")
                written_path = path_security.safe_write_new_file(
                    project_root,
                    safe_rel,
                    raw_bytes,
                    settings.max_file_size_bytes,
                )
                created_paths.append(written_path)
                staged_uploads.append((safe_rel, raw_bytes))
                pf = DomainService._upsert_managed_file_record(
                    db, project_id, safe_rel, raw_bytes, path_security
                )
                created_records.append(pf)
            except AppException as exc:
                skipped += 1
                errors.append(f"{item.relative_path}: {exc.message}")

        if created_records:
            project.updated_at = datetime.now(timezone.utc)
            uploaded_rels: list[str] = []
            if storage is not None and storage.is_remote:
                try:
                    for safe_rel, raw_bytes in staged_uploads:
                        storage.upload_bytes(project.owner_id, project_id, safe_rel, raw_bytes)
                        uploaded_rels.append(safe_rel)
                except Exception:
                    db.rollback()
                    for rel in uploaded_rels:
                        storage.delete_object(project.owner_id, project_id, rel, strict=False)
                    for written in created_paths:
                        try:
                            written.unlink(missing_ok=True)
                        except OSError:
                            pass
                    raise
            try:
                _commit_or_raise(db)
            except Exception:
                if storage is not None and storage.is_remote:
                    for rel in uploaded_rels:
                        storage.delete_object(project.owner_id, project_id, rel, strict=False)
                for written in created_paths:
                    try:
                        written.unlink(missing_ok=True)
                    except OSError:
                        pass
                raise
            for pf in created_records:
                db.refresh(pf)

        return FileUploadResponse(
            project_id=project_id,
            uploaded_count=len(created_records),
            skipped_count=skipped,
            files=[ProjectFileRead.model_validate(pf) for pf in created_records],
            errors=errors,
        )

    @staticmethod
    def get_project_file(db: Session, project_id: int, file_id: int) -> ProjectFile:
        pf = db.get(ProjectFile, file_id)
        if pf is None or pf.project_id != project_id or pf.status != "active":
            raise AppException(
                message=f"ProjectFile {file_id} not found for project {project_id}.",
                code="NOT_FOUND",
                status_code=404,
            )
        return pf

    @staticmethod
    def read_project_file_content(
        db: Session,
        project_id: int,
        file_id: int,
        settings: Settings,
        path_security: PathSecurityService,
    ) -> FileContentResponse:
        project = DomainService.get_project(db, project_id)
        pf = db.get(ProjectFile, file_id)
        if pf is None or pf.project_id != project_id or pf.status != "active":
            raise AppException(
                message=f"ProjectFile {file_id} not found for project {project_id}.",
                code="NOT_FOUND",
                status_code=404,
            )
        project_root = path_security.validate_project_root(project.root_path)
        raw_bytes = path_security.safe_open_read_bytes(
            project_root, pf.relative_path, settings.max_file_size_bytes
        )
        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise AppException(
                message="File is not valid UTF-8 text.",
                code="INVALID_ENCODING",
                status_code=400,
            ) from exc

        actual_sha256 = hashlib.sha256(raw_bytes).hexdigest()
        return FileContentResponse(
            id=pf.id,
            project_id=pf.project_id,
            relative_path=pf.relative_path,
            language=pf.language,
            size_bytes=len(raw_bytes),
            sha256_hash=actual_sha256,
            content=text,
        )

    @staticmethod
    def update_project_file_content(
        db: Session,
        project_id: int,
        file_id: int,
        payload: FileContentUpdateRequest,
        settings: Settings,
        path_security: PathSecurityService,
        storage: Optional["StorageService"] = None,
    ) -> FileContentResponse:
        project = DomainService.get_project(db, project_id)
        pf = db.get(ProjectFile, file_id)
        if pf is None or pf.project_id != project_id or pf.status != "active":
            raise AppException(
                message=f"ProjectFile {file_id} not found for project {project_id}.",
                code="NOT_FOUND",
                status_code=404,
            )

        project_root = path_security.validate_project_root(project.root_path)
        previous_bytes = path_security.safe_open_read_bytes(
            project_root, pf.relative_path, settings.max_file_size_bytes
        )
        current_sha256 = hashlib.sha256(previous_bytes).hexdigest()

        expected_sha256 = (payload.expected_sha256 or "").lower()
        if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
            raise AppException(
                message="A valid 64-character hexadecimal expected_sha256 hash is required.",
                code="INVALID_SHA256",
                status_code=422,
            )

        if expected_sha256 != current_sha256:
            raise AppException(
                message="File has been modified since it was loaded. Reload the latest version before saving.",
                code="STALE_FILE_CONFLICT",
                status_code=409,
            )

        new_bytes = payload.content.encode("utf-8")
        new_sha256 = hashlib.sha256(new_bytes).hexdigest()

        path_security.safe_atomic_update_file(
            project_root,
            pf.relative_path,
            new_bytes,
            settings.max_file_size_bytes,
        )

        now = datetime.now(timezone.utc)
        pf.size_bytes = len(new_bytes)
        pf.sha256_hash = new_sha256
        pf.last_modified_at = now
        pf.indexed_at = now
        project.updated_at = now

        if storage is not None and storage.is_remote:
            try:
                storage.upload_bytes(project.owner_id, project_id, pf.relative_path, new_bytes)
            except Exception:
                db.rollback()
                try:
                    path_security.safe_atomic_update_file(
                        project_root,
                        pf.relative_path,
                        previous_bytes,
                        settings.max_file_size_bytes,
                    )
                except Exception:
                    pass
                raise

        try:
            _commit_or_raise(db)
        except Exception:
            if storage is not None and storage.is_remote:
                try:
                    storage.upload_bytes(
                        project.owner_id, project_id, pf.relative_path, previous_bytes
                    )
                except Exception:
                    pass
            # Compensating restore of previous bytes if database commit failed
            try:
                path_security.safe_atomic_update_file(
                    project_root,
                    pf.relative_path,
                    previous_bytes,
                    settings.max_file_size_bytes,
                )
            except Exception:
                pass
            raise

        db.refresh(pf)
        return FileContentResponse(
            id=pf.id,
            project_id=pf.project_id,
            relative_path=pf.relative_path,
            language=pf.language,
            size_bytes=len(new_bytes),
            sha256_hash=new_sha256,
            content=payload.content,
        )

    @staticmethod
    def delete_project_file(
        db: Session,
        project_id: int,
        file_id: int,
        path_security: PathSecurityService,
        storage: Optional["StorageService"] = None,
    ) -> None:
        project = DomainService.get_project(db, project_id)
        pf = db.get(ProjectFile, file_id)
        if pf is None or pf.project_id != project_id or pf.status != "active":
            raise AppException(
                message=f"ProjectFile {file_id} not found for project {project_id}.",
                code="NOT_FOUND",
                status_code=404,
            )
        is_remote = storage is not None and storage.is_remote
        project_root = (
            path_security.ensure_managed_project_root(project.root_path)
            if is_remote
            else path_security.validate_project_root(project.root_path)
        )
        safe_rel = path_security.validate_relative_path(pf.relative_path)
        candidate = project_root / safe_rel
        target: Optional[Path] = None
        if not is_remote or candidate.exists() or candidate.is_symlink():
            target = path_security.resolve_safe_file(project_root, safe_rel)

        pf.status = "removed"
        project.updated_at = datetime.now(timezone.utc)
        _commit_or_raise(db)

        if target is not None:
            try:
                target.unlink()
            except OSError as exc:
                pf.status = "active"
                try:
                    db.commit()
                except SQLAlchemyError:
                    db.rollback()
                raise AppException(
                    message="Failed to delete file from managed workspace.",
                    code="FILE_DELETE_ERROR",
                    status_code=500,
                ) from exc

    @staticmethod
    def create_analysis(db: Session, payload: CodeAnalysisCreate) -> CodeAnalysis:
        DomainService.get_project(db, payload.project_id)
        analysis = CodeAnalysis(
            project_id=payload.project_id,
            trigger_source=payload.trigger_source.strip(),
            summary=payload.summary,
            status="pending",
        )
        db.add(analysis)
        _commit_or_raise(db)
        db.refresh(analysis)
        return analysis

    @staticmethod
    def list_analyses(
        db: Session,
        project_id: Optional[int] = None,
        only_with_findings: bool = False,
        owner_id: Optional[int] = None,
    ) -> list[CodeAnalysis]:
        stmt = select(CodeAnalysis)
        if owner_id is not None:
            stmt = stmt.join(Project, CodeAnalysis.project_id == Project.id).where(
                Project.owner_id == owner_id
            )
        if project_id is not None:
            stmt = stmt.where(CodeAnalysis.project_id == project_id)
        stmt = stmt.order_by(CodeAnalysis.created_at.desc(), CodeAnalysis.id.desc())
        analyses = list(db.scalars(stmt).all())
        if not analyses:
            return []

        # Compute exact finding counts from BugFinding rows associated with each analysis_id
        analysis_ids = [a.id for a in analyses]
        count_rows = db.execute(
            select(BugFinding.analysis_id, func.count(BugFinding.id))
            .where(BugFinding.analysis_id.in_(analysis_ids))
            .group_by(BugFinding.analysis_id)
        ).all()
        counts_by_id = {aid: int(cnt) for aid, cnt in count_rows}

        for analysis in analyses:
            analysis.total_findings = counts_by_id.get(analysis.id, 0)

        if only_with_findings:
            return [a for a in analyses if a.total_findings > 0 and a.status != "failed"]
        return analyses

    @staticmethod
    def get_analysis(db: Session, analysis_id: int) -> CodeAnalysis:
        analysis = db.get(CodeAnalysis, analysis_id)
        if analysis is None:
            raise AppException(
                message=f"CodeAnalysis {analysis_id} not found.",
                code="NOT_FOUND",
                status_code=404,
            )
        return analysis

    @staticmethod
    def update_analysis(
        db: Session, analysis_id: int, payload: CodeAnalysisUpdate
    ) -> CodeAnalysis:
        analysis = DomainService.get_analysis(db, analysis_id)
        now = datetime.now(timezone.utc)
        if payload.status is not None:
            analysis.status = payload.status
            if payload.status == "running" and analysis.started_at is None:
                analysis.started_at = now
            if payload.status in ("completed", "failed"):
                if analysis.started_at is None:
                    analysis.started_at = now
                analysis.completed_at = now
        if payload.summary is not None:
            analysis.summary = payload.summary
        if payload.total_files_scanned is not None:
            analysis.total_files_scanned = payload.total_files_scanned
        if payload.total_findings is not None:
            analysis.total_findings = payload.total_findings
        _commit_or_raise(db)
        db.refresh(analysis)
        return analysis

    @staticmethod
    def create_finding(
        db: Session, analysis_id: int, payload: BugFindingCreate
    ) -> BugFinding:
        analysis = DomainService.get_analysis(db, analysis_id)
        if payload.project_file_id is not None:
            project_file = db.get(ProjectFile, payload.project_file_id)
            if project_file is None or project_file.project_id != analysis.project_id:
                raise AppException(
                    message="Referenced project_file_id does not belong to this analysis's project.",
                    code="INVALID_REFERENCE",
                    status_code=400,
                )

        finding = BugFinding(
            analysis_id=analysis_id,
            project_file_id=payload.project_file_id,
            title=payload.title.strip(),
            description=payload.description,
            severity=payload.severity,
            category=payload.category.strip(),
            rule_id=payload.rule_id,
            detection_source=payload.detection_source,
            suggested_resolution=payload.suggested_resolution,
            line_start=payload.line_start,
            line_end=payload.line_end,
            column_number=payload.column_number,
            confidence=payload.confidence,
        )
        db.add(finding)
        analysis.total_findings = analysis.total_findings + 1
        _commit_or_raise(db)
        db.refresh(finding)
        return finding

    @staticmethod
    def serialize_finding(finding: BugFinding) -> BugFindingRead:
        analysis = finding.analysis
        pf = finding.project_file
        return BugFindingRead(
            id=finding.id,
            analysis_id=finding.analysis_id,
            project_id=analysis.project_id if analysis else None,
            project_file_id=finding.project_file_id,
            relative_path=pf.relative_path if pf else None,
            language=pf.language if pf else None,
            title=finding.title,
            description=finding.description,
            severity=finding.severity,
            category=finding.category,
            rule_id=finding.rule_id,
            detection_source=finding.detection_source,
            suggested_resolution=finding.suggested_resolution,
            line_start=finding.line_start,
            line_end=finding.line_end,
            column_number=finding.column_number,
            status=finding.status,
            dismissal_reason=finding.dismissal_reason,
            confidence=finding.confidence,
            created_at=finding.created_at,
            updated_at=finding.updated_at,
            resolved_at=finding.resolved_at,
        )

    @staticmethod
    def list_findings(db: Session, analysis_id: int) -> list[BugFinding]:
        DomainService.get_analysis(db, analysis_id)
        stmt = (
            select(BugFinding)
            .where(BugFinding.analysis_id == analysis_id)
            .order_by(BugFinding.id.desc())
        )
        return list(db.scalars(stmt).all())

    @staticmethod
    def list_project_findings(db: Session, project_id: int) -> list[BugFinding]:
        DomainService.get_project(db, project_id)
        stmt = (
            select(BugFinding)
            .join(CodeAnalysis, BugFinding.analysis_id == CodeAnalysis.id)
            .where(CodeAnalysis.project_id == project_id)
            .order_by(BugFinding.id.desc())
        )
        return list(db.scalars(stmt).all())

    @staticmethod
    def get_finding(db: Session, finding_id: int) -> BugFinding:
        finding = db.get(BugFinding, finding_id)
        if finding is None:
            raise AppException(
                message=f"BugFinding {finding_id} not found.",
                code="NOT_FOUND",
                status_code=404,
            )
        return finding

    @staticmethod
    def update_finding(
        db: Session, finding_id: int, payload: BugFindingUpdate
    ) -> BugFinding:
        finding = DomainService.get_finding(db, finding_id)
        now = datetime.now(timezone.utc)
        if payload.status is not None:
            finding.status = payload.status
            if payload.status == "resolved":
                if finding.resolved_at is None:
                    finding.resolved_at = now
            else:
                finding.resolved_at = None
        if payload.severity is not None:
            finding.severity = payload.severity
        if payload.description is not None:
            finding.description = payload.description
        if payload.dismissal_reason is not None:
            finding.dismissal_reason = payload.dismissal_reason.strip() or None
        finding.updated_at = now
        _commit_or_raise(db)
        db.refresh(finding)
        return finding

    @staticmethod
    def create_repair(db: Session, finding_id: int, payload: RepairCreate) -> Repair:
        DomainService.get_finding(db, finding_id)
        repair = Repair(
            bug_finding_id=finding_id,
            summary=payload.summary.strip(),
            patch_diff=payload.patch_diff,
            status="proposed",
            verified_by_tests=payload.verified_by_tests,
        )
        db.add(repair)
        db.flush()
        db.add(
            RepairHistory(
                repair_id=repair.id,
                action="created",
                previous_status=None,
                new_status="proposed",
                notes=payload.notes,
            )
        )
        _commit_or_raise(db)
        db.refresh(repair)
        return repair

    @staticmethod
    def list_repairs(db: Session) -> list[Repair]:
        stmt = select(Repair).order_by(Repair.created_at.desc(), Repair.id.desc())
        return list(db.scalars(stmt).all())

    @staticmethod
    def get_repair(db: Session, repair_id: int) -> Repair:
        repair = db.get(Repair, repair_id)
        if repair is None:
            raise AppException(
                message=f"Repair {repair_id} not found.",
                code="NOT_FOUND",
                status_code=404,
            )
        return repair

    @staticmethod
    def update_repair(db: Session, repair_id: int, payload: RepairUpdate) -> Repair:
        repair = DomainService.get_repair(db, repair_id)
        previous_status = repair.status
        if payload.summary is not None:
            repair.summary = payload.summary.strip()
        if payload.patch_diff is not None:
            repair.patch_diff = payload.patch_diff
        if payload.verified_by_tests is not None:
            repair.verified_by_tests = payload.verified_by_tests
        if payload.status is not None:
            repair.status = payload.status

        if payload.status is not None and payload.status != previous_status:
            db.add(
                RepairHistory(
                    repair_id=repair.id,
                    action=f"status_changed_to_{payload.status}",
                    previous_status=previous_status,
                    new_status=payload.status,
                    notes=payload.notes,
                )
            )
        _commit_or_raise(db)
        db.refresh(repair)
        return repair

    @staticmethod
    def list_repair_history(db: Session, repair_id: int) -> list[RepairHistory]:
        DomainService.get_repair(db, repair_id)
        stmt = (
            select(RepairHistory)
            .where(RepairHistory.repair_id == repair_id)
            .order_by(RepairHistory.created_at.asc(), RepairHistory.id.asc())
        )
        return list(db.scalars(stmt).all())

    @staticmethod
    def get_dashboard_overview(db: Session) -> DashboardOverviewResponse:
        active_statuses = ("open", "in_progress", "reopened")
        total_users = db.scalar(select(func.count()).select_from(User)) or 0
        total_projects = db.scalar(select(func.count()).select_from(Project)) or 0
        total_analyses = db.scalar(select(func.count()).select_from(CodeAnalysis)) or 0
        all_findings = list(
            db.scalars(
                select(BugFinding).order_by(BugFinding.id.desc())
            ).all()
        )
        seen_keys: set[tuple[object, ...]] = set()
        active_bugs = 0
        resolved_bugs = 0
        for f in all_findings:
            dedup_key = (
                ("file", f.project_file_id, (f.rule_id or "").strip(), f.title.strip())
                if f.project_file_id is not None
                else ("id", f.id)
            )
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            if f.status in active_statuses:
                active_bugs += 1
            elif f.status == "resolved":
                resolved_bugs += 1
        total_repairs = db.scalar(select(func.count()).select_from(Repair)) or 0
        recent = list(
            db.scalars(
                select(CodeAnalysis)
                .order_by(CodeAnalysis.created_at.desc(), CodeAnalysis.id.desc())
                .limit(5)
            ).all()
        )
        return DashboardOverviewResponse(
            total_projects=total_projects,
            total_analyses=total_analyses,
            total_open_findings=active_bugs,
            total_repairs=total_repairs,
            total_users=total_users,
            active_bugs=active_bugs,
            resolved_bugs=resolved_bugs,
            recent_analyses=recent,
        )

    @staticmethod
    def get_user_dashboard(db: Session, current_user: User) -> UserDashboardResponse:
        from app.services.repair_service import RepairService

        my_projects = DomainService.list_projects_with_counts(db, owner_id=current_user.id)
        my_project_ids = [p.id for p in my_projects]

        if not my_project_ids:
            return UserDashboardResponse(
                user=UserRead.model_validate(current_user),
                total_projects=0,
                total_analyses=0,
                total_detected_issues=0,
                active_bugs=0,
                resolved_bugs=0,
                in_progress_bugs=0,
                reopened_bugs=0,
                dismissed_bugs=0,
                severity_counts={"critical": 0, "high": 0, "medium": 0, "low": 0},
                total_repairs=0,
                pending_approvals=0,
                applied_repairs=0,
                verified_repairs=0,
                rolled_back_repairs=0,
                projects=[],
                recent_analyses=[],
                recent_repairs=[],
                recent_findings=[],
            )

        my_analyses = DomainService.list_analyses(db, owner_id=current_user.id)
        ana_ids = [a.id for a in my_analyses]

        active_statuses = ("open", "in_progress", "reopened")
        sev_counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
        total_issues = 0
        active_bugs = 0
        resolved_bugs = 0
        in_progress_bugs = 0
        reopened_bugs = 0
        dismissed_bugs = 0
        recent_findings_list: list[BugFindingRead] = []

        if ana_ids:
            all_findings = list(
                db.scalars(
                    select(BugFinding)
                    .where(BugFinding.analysis_id.in_(ana_ids))
                    .order_by(BugFinding.id.desc())
                ).all()
            )
            seen_keys: set[tuple[object, ...]] = set()
            unique_findings: list[BugFinding] = []
            for f in all_findings:
                dedup_key = (
                    ("file", f.project_file_id, (f.rule_id or "").strip(), f.title.strip())
                    if f.project_file_id is not None
                    else ("id", f.id)
                )
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)
                unique_findings.append(f)

            for f in unique_findings:
                total_issues += 1
                if f.status in active_statuses:
                    active_bugs += 1
                    sev_key = (f.severity or "medium").lower()
                    sev_counts[sev_key] = sev_counts.get(sev_key, 0) + 1
                    if f.status == "in_progress":
                        in_progress_bugs += 1
                    elif f.status == "reopened":
                        reopened_bugs += 1
                elif f.status == "resolved":
                    resolved_bugs += 1
                elif f.status == "dismissed":
                    dismissed_bugs += 1

            unique_findings.sort(key=lambda item: (item.updated_at or item.created_at, item.id), reverse=True)
            recent_findings_list = [
                DomainService.serialize_finding(f) for f in unique_findings[:8]
            ]

        my_repairs = list(
            db.scalars(
                select(Repair)
                .where(Repair.project_id.in_(my_project_ids))
                .order_by(Repair.created_at.desc(), Repair.id.desc())
            ).all()
        )
        pending = sum(1 for r in my_repairs if r.approval_status == "awaiting_approval")
        applied = sum(1 for r in my_repairs if r.application_status == "applied")
        verified = sum(1 for r in my_repairs if r.verification_status == "passed")
        rolled_back = sum(1 for r in my_repairs if r.application_status == "rolled_back")

        return UserDashboardResponse(
            user=UserRead.model_validate(current_user),
            total_projects=len(my_projects),
            total_analyses=len(my_analyses),
            total_detected_issues=total_issues,
            active_bugs=active_bugs,
            resolved_bugs=resolved_bugs,
            in_progress_bugs=in_progress_bugs,
            reopened_bugs=reopened_bugs,
            dismissed_bugs=dismissed_bugs,
            severity_counts=sev_counts,
            total_repairs=len(my_repairs),
            pending_approvals=pending,
            applied_repairs=applied,
            verified_repairs=verified,
            rolled_back_repairs=rolled_back,
            projects=my_projects,
            recent_analyses=[CodeAnalysisRead.model_validate(a) for a in my_analyses[:6]],
            recent_repairs=[RepairService.serialize_repair(r) for r in my_repairs[:6]],
            recent_findings=recent_findings_list,
        )
