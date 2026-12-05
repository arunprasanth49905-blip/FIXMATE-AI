"""Phase 4 AI-assisted repair lifecycle service: generate, preview, approve, apply, verify, rollback."""

from datetime import datetime, timezone
import difflib
import hashlib
from typing import TYPE_CHECKING, Optional

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import AppException
from app.models.bug_finding import BugFinding
from app.models.code_analysis import CodeAnalysis
from app.models.project import Project
from app.models.project_file import ProjectFile
from app.models.repair import Repair
from app.models.repair_history import RepairHistory
from app.schemas.domain import (
    DetectedFindingBrief,
    RepairGenerateRequest,
    RepairPreviewResponse,
    RepairRead,
    RepairVerifyResponse,
)
from app.services.analysis_types import DetectedFinding
from app.services.domain_service import DomainService, _commit_or_raise
from app.services.gemini_repair_service import GeminiRepairService
from app.services.path_security import PathSecurityService

if TYPE_CHECKING:
    from app.services.storage_service import StorageService
from app.services.static_analysis_service import StaticAnalysisService


def _build_unified_diff(relative_path: str, original: str, proposed: str) -> tuple[str, int, int]:
    orig_lines = original.splitlines(keepends=True)
    prop_lines = proposed.splitlines(keepends=True)
    diff_lines = list(
        difflib.unified_diff(
            orig_lines,
            prop_lines,
            fromfile=f"a/{relative_path}",
            tofile=f"b/{relative_path}",
        )
    )
    added = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
    removed = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))
    return "".join(diff_lines), added, removed


def _finding_matches(target: BugFinding, candidate: DetectedFinding) -> bool:
    if target.rule_id and candidate.rule_id and target.rule_id == candidate.rule_id:
        if target.line_start is None or candidate.line_start is None:
            return True
        return abs(target.line_start - candidate.line_start) <= 3
    if target.title.strip().lower() == candidate.title.strip().lower():
        if target.line_start is None or candidate.line_start is None:
            return True
        return abs(target.line_start - candidate.line_start) <= 3
    return False


class RepairService:
    """Manages end-to-end user-controlled code repairs with strict safety guards."""

    @staticmethod
    def _validate_finding_scope(
        db: Session,
        *,
        project_id: int,
        file_id: int,
        analysis_id: int,
        finding_id: int,
        path_security: PathSecurityService,
    ) -> tuple[Project, ProjectFile, CodeAnalysis, BugFinding, str]:
        project = DomainService.get_project(db, project_id)
        pf = db.get(ProjectFile, file_id)
        if pf is None or pf.project_id != project_id or pf.status != "active":
            raise AppException(
                message=f"Active ProjectFile {file_id} not found for project {project_id}.",
                code="INVALID_REFERENCE",
                status_code=404,
            )

        analysis = DomainService.get_analysis(db, analysis_id)
        if analysis.project_id != project_id:
            raise AppException(
                message=f"CodeAnalysis {analysis_id} does not belong to project {project_id}.",
                code="INVALID_REFERENCE",
                status_code=400,
            )

        finding = DomainService.get_finding(db, finding_id)
        if finding.analysis_id != analysis_id:
            raise AppException(
                message=f"BugFinding {finding_id} does not belong to analysis {analysis_id}.",
                code="INVALID_REFERENCE",
                status_code=400,
            )
        if finding.project_file_id != file_id:
            raise AppException(
                message=f"BugFinding {finding_id} does not target file {file_id}.",
                code="INVALID_REFERENCE",
                status_code=400,
            )

        language = pf.language or path_security.get_managed_file_language(pf.relative_path)
        if language not in ("Python", "JavaScript", "TypeScript"):
            raise AppException(
                message="AI repair is only supported for Python, JavaScript, and TypeScript source files.",
                code="UNSUPPORTED_FILE_TYPE",
                status_code=400,
            )

        return project, pf, analysis, finding, language

    @staticmethod
    def serialize_repair(repair: Repair) -> RepairRead:
        finding = repair.bug_finding
        pf = finding.project_file if finding else None
        analysis = finding.analysis if finding else None
        project = analysis.project if analysis else (pf.project if pf else None)
        return RepairRead(
            id=repair.id,
            bug_finding_id=repair.bug_finding_id,
            project_id=repair.project_id or (analysis.project_id if analysis else None),
            project_name=project.name if project else None,
            project_file_id=repair.project_file_id or (finding.project_file_id if finding else None),
            relative_path=pf.relative_path if pf else None,
            language=pf.language if pf else None,
            analysis_id=repair.analysis_id or (finding.analysis_id if finding else None),
            finding_title=finding.title if finding else None,
            finding_severity=finding.severity if finding else None,
            finding_rule_id=finding.rule_id if finding else None,
            finding_line_start=finding.line_start if finding else None,
            summary=repair.summary,
            patch_diff=repair.patch_diff,
            status=repair.status,
            verified_by_tests=repair.verified_by_tests,
            original_sha256=repair.original_sha256,
            proposed_sha256=repair.proposed_sha256,
            explanation=repair.explanation,
            expected_impact=repair.expected_impact,
            potential_risks=repair.potential_risks,
            verification_recommendations=repair.verification_recommendations,
            generation_status=repair.generation_status,
            approval_status=repair.approval_status,
            application_status=repair.application_status,
            verification_status=repair.verification_status,
            verification_summary=repair.verification_summary,
            error_message=repair.error_message,
            applied_at=repair.applied_at,
            rolled_back_at=repair.rolled_back_at,
            created_at=repair.created_at,
            updated_at=repair.updated_at,
        )

    @staticmethod
    async def generate_repair(
        db: Session,
        payload: RepairGenerateRequest,
        *,
        settings: Settings,
        path_security: PathSecurityService,
        gemini_repair: GeminiRepairService,
    ) -> Repair:
        project, pf, analysis, finding, language = RepairService._validate_finding_scope(
            db,
            project_id=payload.project_id,
            file_id=payload.file_id,
            analysis_id=payload.analysis_id,
            finding_id=payload.finding_id,
            path_security=path_security,
        )

        project_root = path_security.validate_project_root(project.root_path)
        raw_bytes = path_security.safe_open_read_bytes(
            project_root, pf.relative_path, settings.max_file_size_bytes
        )
        if b"\x00" in raw_bytes:
            raise AppException(
                message="Binary files cannot be repaired.",
                code="BINARY_FILE_FORBIDDEN",
                status_code=400,
            )
        try:
            original_content = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise AppException(
                message="File content must be valid UTF-8 text.",
                code="INVALID_ENCODING",
                status_code=400,
            ) from exc

        actual_sha256 = hashlib.sha256(raw_bytes).hexdigest()
        if payload.expected_sha256 is not None and payload.expected_sha256.lower() != actual_sha256:
            raise AppException(
                message="Source file changed since the finding was loaded. Re-run analysis before generating a repair.",
                code="STALE_FILE_CONFLICT",
                status_code=409,
            )

        proposal = await gemini_repair.generate_repair(
            relative_path=pf.relative_path,
            language=language,
            source_code=original_content,
            finding_title=finding.title,
            finding_description=finding.description,
            rule_id=finding.rule_id,
            severity=finding.severity,
            line_start=finding.line_start,
        )

        proposed_bytes = proposal.proposed_content.encode("utf-8")
        proposed_sha256 = hashlib.sha256(proposed_bytes).hexdigest()
        diff_text, _, _ = _build_unified_diff(
            pf.relative_path, original_content, proposal.proposed_content
        )

        repair = Repair(
            bug_finding_id=finding.id,
            project_id=project.id,
            project_file_id=pf.id,
            analysis_id=analysis.id,
            summary=proposal.summary,
            patch_diff=diff_text,
            status="proposed",
            verified_by_tests=False,
            original_sha256=actual_sha256,
            proposed_sha256=proposed_sha256,
            original_content_backup=original_content,
            proposed_content=proposal.proposed_content,
            explanation=proposal.explanation,
            expected_impact=proposal.expected_impact,
            potential_risks=proposal.potential_risks,
            verification_recommendations=proposal.verification_recommendations,
            generation_status="generated",
            approval_status="awaiting_approval",
            application_status="not_applied",
            verification_status="not_verified",
        )
        db.add(repair)
        db.flush()
        db.add(
            RepairHistory(
                repair_id=repair.id,
                action="generated",
                previous_status=None,
                new_status="proposed",
                notes=f"AI repair generated for finding #{finding.id} ({pf.relative_path}).",
            )
        )
        _commit_or_raise(db)
        db.refresh(repair)
        return repair

    @staticmethod
    def list_repairs(
        db: Session,
        *,
        project_id: Optional[int] = None,
        owner_id: Optional[int] = None,
        file_id: Optional[int] = None,
        finding_id: Optional[int] = None,
        approval_status: Optional[str] = None,
        application_status: Optional[str] = None,
        verification_status: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Repair]:
        stmt = select(Repair)
        if owner_id is not None:
            stmt = stmt.join(Project, Repair.project_id == Project.id).where(
                Project.owner_id == owner_id
            )
        if project_id is not None:
            stmt = stmt.where(Repair.project_id == project_id)
        if file_id is not None:
            stmt = stmt.where(Repair.project_file_id == file_id)
        if finding_id is not None:
            stmt = stmt.where(Repair.bug_finding_id == finding_id)
        if approval_status is not None:
            stmt = stmt.where(Repair.approval_status == approval_status)
        if application_status is not None:
            stmt = stmt.where(Repair.application_status == application_status)
        if verification_status is not None:
            stmt = stmt.where(Repair.verification_status == verification_status)
        stmt = (
            stmt.order_by(Repair.created_at.desc(), Repair.id.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(db.scalars(stmt).all())

    @staticmethod
    def get_repair_preview(db: Session, repair_id: int) -> RepairPreviewResponse:
        repair = DomainService.get_repair(db, repair_id)
        finding = repair.bug_finding
        pf = finding.project_file if finding else None
        rel_path = pf.relative_path if pf else "unknown"
        original_content = repair.original_content_backup or ""
        proposed_content = repair.proposed_content or ""
        diff_text, added, removed = _build_unified_diff(
            rel_path, original_content, proposed_content
        )
        return RepairPreviewResponse(
            repair=RepairService.serialize_repair(repair),
            original_content=original_content,
            proposed_content=proposed_content,
            unified_diff=diff_text or (repair.patch_diff or ""),
            added_lines=added,
            removed_lines=removed,
        )

    @staticmethod
    def approve_repair(db: Session, repair_id: int, notes: Optional[str] = None) -> Repair:
        repair = DomainService.get_repair(db, repair_id)
        if repair.approval_status == "rejected":
            raise AppException(
                message="Rejected repairs cannot be approved. Generate a new repair proposal.",
                code="INVALID_REPAIR_STATE",
                status_code=409,
            )
        if repair.application_status in ("applied", "rolled_back"):
            raise AppException(
                message="Repair has already been applied or rolled back.",
                code="INVALID_REPAIR_STATE",
                status_code=409,
            )
        if repair.approval_status == "approved":
            return repair

        prev_status = repair.status
        repair.approval_status = "approved"
        repair.status = "approved"
        db.add(
            RepairHistory(
                repair_id=repair.id,
                action="approved",
                previous_status=prev_status,
                new_status="approved",
                notes=notes or "User explicitly approved repair proposal.",
            )
        )
        _commit_or_raise(db)
        db.refresh(repair)
        return repair

    @staticmethod
    def reject_repair(db: Session, repair_id: int, notes: Optional[str] = None) -> Repair:
        repair = DomainService.get_repair(db, repair_id)
        if repair.application_status == "applied":
            raise AppException(
                message="Applied repairs cannot be rejected. Use rollback instead.",
                code="INVALID_REPAIR_STATE",
                status_code=409,
            )
        if repair.approval_status == "rejected":
            return repair

        prev_status = repair.status
        repair.approval_status = "rejected"
        repair.status = "rejected"
        db.add(
            RepairHistory(
                repair_id=repair.id,
                action="rejected",
                previous_status=prev_status,
                new_status="rejected",
                notes=notes or "User rejected repair proposal without modifying files.",
            )
        )
        _commit_or_raise(db)
        db.refresh(repair)
        return repair

    @staticmethod
    def apply_repair(
        db: Session,
        repair_id: int,
        expected_original_sha256: str,
        *,
        settings: Settings,
        path_security: PathSecurityService,
        storage: Optional["StorageService"] = None,
    ) -> Repair:
        repair = DomainService.get_repair(db, repair_id)

        if repair.approval_status != "approved":
            raise AppException(
                message="Repair must be explicitly approved before it can be applied.",
                code="REPAIR_NOT_APPROVED",
                status_code=409,
            )
        if repair.application_status == "applied":
            raise AppException(
                message="Repair has already been applied.",
                code="REPAIR_ALREADY_APPLIED",
                status_code=409,
            )
        if repair.application_status == "rolled_back":
            raise AppException(
                message="Rolled-back repairs cannot be re-applied. Generate a new proposal.",
                code="INVALID_REPAIR_STATE",
                status_code=409,
            )
        if repair.proposed_content is None or not repair.original_sha256 or not repair.proposed_sha256:
            raise AppException(
                message="Repair proposal content or hash metadata is incomplete.",
                code="INVALID_REPAIR_STATE",
                status_code=400,
            )
        if repair.original_content_backup is None or (
            hashlib.sha256(repair.original_content_backup.encode("utf-8")).hexdigest()
            != repair.original_sha256
        ):
            raise AppException(
                message="Original source backup failed integrity verification.",
                code="BACKUP_INTEGRITY_ERROR",
                status_code=500,
            )

        if (
            repair.project_id is None
            or repair.project_file_id is None
            or repair.analysis_id is None
        ):
            raise AppException(
                message="Repair is missing project, file, or analysis references.",
                code="INVALID_REFERENCE",
                status_code=400,
            )

        project, pf, _, finding, _ = RepairService._validate_finding_scope(
            db,
            project_id=repair.project_id,
            file_id=repair.project_file_id,
            analysis_id=repair.analysis_id,
            finding_id=repair.bug_finding_id,
            path_security=path_security,
        )

        if expected_original_sha256.lower() != repair.original_sha256:
            raise AppException(
                message="Expected SHA-256 does not match the repair's original source version.",
                code="STALE_FILE_CONFLICT",
                status_code=409,
            )

        project_root = path_security.validate_project_root(project.root_path)
        current_bytes = path_security.safe_open_read_bytes(
            project_root, pf.relative_path, settings.max_file_size_bytes
        )
        current_sha256 = hashlib.sha256(current_bytes).hexdigest()
        if current_sha256 != repair.original_sha256:
            raise AppException(
                message="Source file has changed since this repair was generated. Generate a fresh repair.",
                code="STALE_FILE_CONFLICT",
                status_code=409,
            )

        proposed_bytes = repair.proposed_content.encode("utf-8")
        backup_bytes = repair.original_content_backup.encode("utf-8")

        path_security.safe_atomic_update_file(
            project_root,
            pf.relative_path,
            proposed_bytes,
            settings.max_file_size_bytes,
        )

        now = datetime.now(timezone.utc)
        prev_status = repair.status
        pf.size_bytes = len(proposed_bytes)
        pf.sha256_hash = repair.proposed_sha256
        pf.last_modified_at = now
        pf.indexed_at = now
        project.updated_at = now

        repair.application_status = "applied"
        repair.status = "applied"
        repair.applied_at = now
        repair.error_message = None
        if finding.status in ("open", "reopened"):
            finding.status = "in_progress"
            finding.updated_at = now
        db.add(
            RepairHistory(
                repair_id=repair.id,
                action="applied",
                previous_status=prev_status,
                new_status="applied",
                notes=f"Atomically applied repair to {pf.relative_path}.",
            )
        )

        if storage is not None and storage.is_remote:
            try:
                storage.upload_bytes(project.owner_id, project.id, pf.relative_path, proposed_bytes)
            except Exception:
                db.rollback()
                try:
                    path_security.safe_atomic_update_file(
                        project_root,
                        pf.relative_path,
                        backup_bytes,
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
                    storage.upload_bytes(project.owner_id, project.id, pf.relative_path, backup_bytes)
                except Exception:
                    pass
            try:
                path_security.safe_atomic_update_file(
                    project_root,
                    pf.relative_path,
                    backup_bytes,
                    settings.max_file_size_bytes,
                )
            except Exception:
                pass
            raise

        db.refresh(repair)
        return repair

    @staticmethod
    def verify_repair(
        db: Session,
        repair_id: int,
        *,
        settings: Settings,
        path_security: PathSecurityService,
        static_service: Optional[StaticAnalysisService] = None,
    ) -> RepairVerifyResponse:
        repair = DomainService.get_repair(db, repair_id)
        if repair.application_status != "applied":
            raise AppException(
                message="Only applied repairs can be verified.",
                code="REPAIR_NOT_APPLIED",
                status_code=409,
            )
        if repair.project_id is None or repair.project_file_id is None or repair.analysis_id is None:
            raise AppException(
                message="Repair is missing project, file, or analysis references.",
                code="INVALID_REFERENCE",
                status_code=400,
            )

        project, pf, _, finding, language = RepairService._validate_finding_scope(
            db,
            project_id=repair.project_id,
            file_id=repair.project_file_id,
            analysis_id=repair.analysis_id,
            finding_id=repair.bug_finding_id,
            path_security=path_security,
        )

        project_root = path_security.validate_project_root(project.root_path)
        analyzer = static_service or StaticAnalysisService()

        verification_status = "inconclusive"
        target_finding_resolved = False
        new_findings: list[DetectedFinding] = []
        summary = ""

        try:
            raw_bytes = path_security.safe_open_read_bytes(
                project_root, pf.relative_path, settings.max_file_size_bytes
            )
            if b"\x00" in raw_bytes:
                summary = "Verification inconclusive: file contains binary null bytes."
            else:
                source_code = raw_bytes.decode("utf-8")
                new_findings, parse_failed = analyzer.analyze_file(language, source_code)
                still_present = any(_finding_matches(finding, cand) for cand in new_findings)
                is_syntax_target = (finding.rule_id or "") in ("PY001", "JS001", "TS001")

                if parse_failed and not is_syntax_target:
                    verification_status = "inconclusive"
                    summary = (
                        f"Verification inconclusive: syntax parse error prevented full verification "
                        f"({len(new_findings)} finding(s) detected)."
                    )
                elif still_present:
                    verification_status = "failed"
                    summary = (
                        f"Verification failed: target finding '{finding.title}' still detected "
                        f"({len(new_findings)} total finding(s) in {pf.relative_path})."
                    )
                else:
                    verification_status = "passed"
                    target_finding_resolved = True
                    summary = (
                        f"Verification passed: target finding '{finding.title}' no longer detected in "
                        f"{pf.relative_path}. {len(new_findings)} remaining static finding(s)."
                    )
        except (AppException, UnicodeDecodeError) as exc:
            msg = exc.message if isinstance(exc, AppException) else "Invalid UTF-8 encoding."
            verification_status = "inconclusive"
            summary = f"Verification inconclusive: {msg}"

        repair.verification_status = verification_status
        repair.verification_summary = summary
        repair.verified_by_tests = verification_status == "passed"
        verify_now = datetime.now(timezone.utc)
        if verification_status == "passed":
            finding.status = "resolved"
            finding.resolved_at = verify_now
            finding.updated_at = verify_now

        db.add(
            RepairHistory(
                repair_id=repair.id,
                action=f"verified_{verification_status}",
                previous_status=repair.status,
                new_status=repair.status,
                notes=summary,
            )
        )
        _commit_or_raise(db)
        db.refresh(repair)

        return RepairVerifyResponse(
            repair=RepairService.serialize_repair(repair),
            verification_status=verification_status,
            target_finding_resolved=target_finding_resolved,
            remaining_findings_count=len(new_findings),
            findings=[
                DetectedFindingBrief(
                    rule_id=f.rule_id,
                    title=f.title,
                    description=f.description,
                    severity=f.severity,
                    category=f.category,
                    line_start=f.line_start,
                    detection_source=f.detection_source,
                )
                for f in new_findings
            ],
            summary=summary,
        )

    @staticmethod
    def rollback_repair(
        db: Session,
        repair_id: int,
        expected_current_sha256: str,
        *,
        settings: Settings,
        path_security: PathSecurityService,
        notes: Optional[str] = None,
        storage: Optional["StorageService"] = None,
    ) -> Repair:
        repair = DomainService.get_repair(db, repair_id)
        if repair.application_status == "rolled_back":
            raise AppException(
                message="Repair has already been rolled back.",
                code="REPAIR_ALREADY_ROLLED_BACK",
                status_code=409,
            )
        if repair.application_status != "applied":
            raise AppException(
                message="Only applied repairs can be rolled back.",
                code="REPAIR_NOT_APPLIED",
                status_code=409,
            )
        if (
            repair.original_content_backup is None
            or not repair.original_sha256
            or not repair.proposed_sha256
            or repair.proposed_content is None
        ):
            raise AppException(
                message="Backup metadata is missing; cannot safely roll back.",
                code="BACKUP_INTEGRITY_ERROR",
                status_code=500,
            )
        backup_bytes = repair.original_content_backup.encode("utf-8")
        if hashlib.sha256(backup_bytes).hexdigest() != repair.original_sha256:
            raise AppException(
                message="Backup integrity check failed; rollback aborted.",
                code="BACKUP_INTEGRITY_ERROR",
                status_code=500,
            )

        if repair.project_id is None or repair.project_file_id is None or repair.analysis_id is None:
            raise AppException(
                message="Repair is missing project, file, or analysis references.",
                code="INVALID_REFERENCE",
                status_code=400,
            )

        project, pf, _, finding, _ = RepairService._validate_finding_scope(
            db,
            project_id=repair.project_id,
            file_id=repair.project_file_id,
            analysis_id=repair.analysis_id,
            finding_id=repair.bug_finding_id,
            path_security=path_security,
        )

        if expected_current_sha256.lower() != repair.proposed_sha256:
            raise AppException(
                message="Expected current SHA-256 does not match the applied repair version.",
                code="STALE_FILE_CONFLICT",
                status_code=409,
            )

        project_root = path_security.validate_project_root(project.root_path)
        current_bytes = path_security.safe_open_read_bytes(
            project_root, pf.relative_path, settings.max_file_size_bytes
        )
        current_sha256 = hashlib.sha256(current_bytes).hexdigest()
        if current_sha256 != repair.proposed_sha256:
            raise AppException(
                message="File has been modified since the repair was applied; rollback aborted to preserve user edits.",
                code="STALE_FILE_CONFLICT",
                status_code=409,
            )

        proposed_bytes = repair.proposed_content.encode("utf-8")
        path_security.safe_atomic_update_file(
            project_root,
            pf.relative_path,
            backup_bytes,
            settings.max_file_size_bytes,
        )

        now = datetime.now(timezone.utc)
        prev_status = repair.status
        pf.size_bytes = len(backup_bytes)
        pf.sha256_hash = repair.original_sha256
        pf.last_modified_at = now
        pf.indexed_at = now
        project.updated_at = now

        repair.application_status = "rolled_back"
        repair.status = "reverted"
        repair.rolled_back_at = now
        repair.verified_by_tests = False
        if finding.status == "resolved":
            finding.status = "reopened"
            finding.resolved_at = None
            finding.updated_at = now
        elif finding.status == "in_progress":
            finding.status = "open"
            finding.resolved_at = None
            finding.updated_at = now

        db.add(
            RepairHistory(
                repair_id=repair.id,
                action="rolled_back",
                previous_status=prev_status,
                new_status="reverted",
                notes=notes or f"Restored original source for {pf.relative_path}.",
            )
        )

        if storage is not None and storage.is_remote:
            try:
                storage.upload_bytes(project.owner_id, project.id, pf.relative_path, backup_bytes)
            except Exception:
                db.rollback()
                try:
                    path_security.safe_atomic_update_file(
                        project_root,
                        pf.relative_path,
                        proposed_bytes,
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
                        project.owner_id, project.id, pf.relative_path, proposed_bytes
                    )
                except Exception:
                    pass
            try:
                path_security.safe_atomic_update_file(
                    project_root,
                    pf.relative_path,
                    proposed_bytes,
                    settings.max_file_size_bytes,
                )
            except Exception:
                pass
            raise

        db.refresh(repair)
        return repair
