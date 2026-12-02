"""Database-backed service layer for Phase 2 domain entities."""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.models.bug_finding import BugFinding
from app.models.code_analysis import CodeAnalysis
from app.models.project import Project
from app.models.project_file import ProjectFile
from app.models.repair import Repair
from app.models.repair_history import RepairHistory
from app.schemas.domain import (
    BugFindingCreate,
    BugFindingRead,
    BugFindingUpdate,
    CodeAnalysisCreate,
    CodeAnalysisUpdate,
    DashboardOverviewResponse,
    ProjectCreate,
    ProjectFileCreate,
    ProjectUpdate,
    RepairCreate,
    RepairUpdate,
)
from app.services.path_security import PathSecurityService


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
    ) -> Project:
        root_path_value = payload.root_path.strip()
        if path_security is not None:
            canonical_root = path_security.validate_project_root(root_path_value)
            root_path_value = str(canonical_root)

        project = Project(
            name=payload.name.strip(),
            root_path=root_path_value,
            repository_url=payload.repository_url.strip() if payload.repository_url else None,
            language=payload.language.strip() if payload.language else None,
            description=payload.description,
        )
        db.add(project)
        _commit_or_raise(
            db,
            duplicate_message="A project with this name or root_path already exists.",
        )
        db.refresh(project)
        return project

    @staticmethod
    def list_projects(db: Session) -> list[Project]:
        stmt = select(Project).order_by(Project.created_at.desc(), Project.id.desc())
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
    def list_analyses(db: Session, project_id: Optional[int] = None) -> list[CodeAnalysis]:
        stmt = select(CodeAnalysis)
        if project_id is not None:
            stmt = stmt.where(CodeAnalysis.project_id == project_id)
        stmt = stmt.order_by(CodeAnalysis.created_at.desc(), CodeAnalysis.id.desc())
        return list(db.scalars(stmt).all())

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
            confidence=finding.confidence,
            created_at=finding.created_at,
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
        if payload.status is not None:
            finding.status = payload.status
        if payload.severity is not None:
            finding.severity = payload.severity
        if payload.description is not None:
            finding.description = payload.description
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
        total_projects = db.scalar(select(func.count()).select_from(Project)) or 0
        total_analyses = db.scalar(select(func.count()).select_from(CodeAnalysis)) or 0
        total_open_findings = (
            db.scalar(
                select(func.count()).select_from(BugFinding).where(BugFinding.status == "open")
            )
            or 0
        )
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
            total_open_findings=total_open_findings,
            total_repairs=total_repairs,
            recent_analyses=recent,
        )
