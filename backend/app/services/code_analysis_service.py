"""Orchestrates static + Gemini-assisted code analysis and persists findings."""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.models.bug_finding import BugFinding
from app.models.code_analysis import CodeAnalysis
from app.models.project_file import ProjectFile
from app.services.analysis_types import DetectedFinding
from app.services.domain_service import DomainService
from app.services.gemini_analysis_service import GeminiAnalysisService
from app.services.path_security import PathSecurityService
from app.services.project_graph_service import ProjectGraphService
from app.services.static_analysis_service import StaticAnalysisService
from app.services.symbol_index_service import parse_tsconfig_json

logger = get_logger(__name__)


class CodeAnalysisService:
    """Runs read-only static + optional Gemini analysis and stores CodeAnalysis/BugFinding."""

    def __init__(
        self,
        settings: Settings,
        path_security: PathSecurityService,
        static_service: Optional[StaticAnalysisService] = None,
        gemini_analysis_service: Optional[GeminiAnalysisService] = None,
        project_graph_service: Optional[ProjectGraphService] = None,
    ) -> None:
        self._settings = settings
        self._path_security = path_security
        self._static = static_service or StaticAnalysisService()
        self._gemini = gemini_analysis_service or GeminiAnalysisService(settings)
        self._graph = project_graph_service or ProjectGraphService()

    @staticmethod
    def _is_duplicate_finding(
        existing: list[DetectedFinding], candidate: DetectedFinding
    ) -> bool:
        cand_title = candidate.title.lower().strip()
        for item in existing:
            if item.line_start == candidate.line_start:
                if item.title.lower().strip() == cand_title:
                    return True
                if (
                    item.rule_id
                    and candidate.rule_id
                    and item.rule_id == candidate.rule_id
                    and item.detection_source == candidate.detection_source
                ):
                    return True
                if (
                    item.detection_source != candidate.detection_source
                    and item.category == candidate.category
                    and item.line_start is not None
                ):
                    return True
        return False

    @classmethod
    def _deduplicate_findings(cls, findings: list[DetectedFinding]) -> list[DetectedFinding]:
        unique: list[DetectedFinding] = []
        for item in findings:
            if not cls._is_duplicate_finding(unique, item):
                unique.append(item)
        return unique

    async def analyze_project(
        self,
        db: Session,
        project_id: int,
        use_gemini: bool = True,
        file_ids: Optional[list[int]] = None,
    ) -> CodeAnalysis:
        """Analyze indexed project files and persist a new CodeAnalysis history record."""
        project = DomainService.get_project(db, project_id)
        project_root = self._path_security.validate_project_root(project.root_path)

        requested_ids: Optional[list[int]] = None
        if file_ids is not None:
            requested_ids = list(dict.fromkeys(file_ids))
            if not requested_ids:
                raise AppException(
                    message="At least one file ID must be provided for selected-file analysis.",
                    code="INVALID_FILE_SCOPE",
                    status_code=400,
                )

        stmt = select(ProjectFile).where(
            ProjectFile.project_id == project_id,
            ProjectFile.status == "active",
        )
        if requested_ids is not None:
            stmt = stmt.where(ProjectFile.id.in_(requested_ids))
        stmt = stmt.order_by(ProjectFile.relative_path.asc())

        target_files = list(db.scalars(stmt).all())
        if requested_ids is not None and len(target_files) != len(requested_ids):
            raise AppException(
                message="One or more selected files were not found or are not active in this project.",
                code="INVALID_FILE_SCOPE",
                status_code=400,
            )
        if not target_files:
            raise AppException(
                message="No active indexed source files found for this project. Run file discovery first.",
                code="NO_INDEXED_FILES",
                status_code=400,
            )

        started_at = datetime.now(timezone.utc)
        total_bytes = 0
        files_for_gemini: list[tuple[str, str, str]] = []
        findings_by_file_id: dict[int, list[DetectedFinding]] = {}
        source_by_file_id: dict[int, str] = {}
        operational_errors: list[str] = []
        files_scanned = 0

        for pf in target_files:
            language = pf.language or self._path_security.get_supported_language(pf.relative_path)
            if not language:
                continue

            if total_bytes + pf.size_bytes > self._settings.max_analysis_total_bytes:
                operational_errors.append(
                    f"Analysis byte limit ({self._settings.max_analysis_total_bytes} bytes) reached; remaining files skipped."
                )
                break

            try:
                raw_bytes = self._path_security.safe_open_read_bytes(
                    project_root, pf.relative_path, self._settings.max_file_size_bytes
                )
                if b"\x00" in raw_bytes:
                    operational_errors.append(f"{pf.relative_path}: Binary content skipped.")
                    continue
                source_code = raw_bytes.decode("utf-8")
            except (AppException, UnicodeDecodeError) as exc:
                msg = exc.message if isinstance(exc, AppException) else "Invalid UTF-8 encoding."
                operational_errors.append(f"{pf.relative_path}: {msg}")
                continue

            total_bytes += len(raw_bytes)
            files_scanned += 1
            source_by_file_id[pf.id] = source_code

            static_findings, parse_failed = self._static.analyze_file(language, source_code)
            findings_by_file_id[pf.id] = self._deduplicate_findings(list(static_findings))
            if not parse_failed:
                files_for_gemini.append((pf.relative_path, language, source_code))

        # Run project-level cross-file & semantic checks (selected-file scope stays strictly isolated)
        if source_by_file_id:
            all_active_files = list(
                db.scalars(
                    select(ProjectFile)
                    .where(ProjectFile.project_id == project_id, ProjectFile.status == "active")
                    .order_by(ProjectFile.relative_path.asc())
                ).all()
            )

            # Safely read tsconfig.json (if present) for TypeScript path alias resolution
            tsconfig_text: Optional[str] = None
            try:
                ts_bytes = self._path_security.safe_open_read_bytes(
                    project_root, "tsconfig.json", self._settings.max_file_size_bytes
                )
                if b"\x00" not in ts_bytes:
                    tsconfig_text = ts_bytes.decode("utf-8")
            except (AppException, UnicodeDecodeError):
                tsconfig_text = None

            # Phase 6.4: In selected-file mode, safely load direct dependency neighbors for symbol context only
            if requested_ids is not None:
                tsconfig_obj = parse_tsconfig_json(tsconfig_text) if tsconfig_text else None
                neighbor_ids = self._graph.find_direct_dependency_ids(
                    target_files,
                    all_active_files,
                    source_by_file_id,
                    tsconfig=tsconfig_obj,
                )
                pf_by_id = {pf.id: pf for pf in all_active_files}
                for nid in neighbor_ids:
                    neighbor = pf_by_id.get(nid)
                    if neighbor is None or nid in source_by_file_id:
                        continue
                    if total_bytes + neighbor.size_bytes > self._settings.max_analysis_total_bytes:
                        operational_errors.append(
                            f"Dependency '{neighbor.relative_path}' skipped: analysis byte limit ({self._settings.max_analysis_total_bytes} bytes) reached."
                        )
                        break
                    try:
                        n_bytes = self._path_security.safe_open_read_bytes(
                            project_root, neighbor.relative_path, self._settings.max_file_size_bytes
                        )
                        if b"\x00" in n_bytes:
                            operational_errors.append(
                                f"Dependency '{neighbor.relative_path}' unreadable: Binary content skipped."
                            )
                            continue
                        n_src = n_bytes.decode("utf-8")
                    except (AppException, UnicodeDecodeError) as exc:
                        msg = (
                            exc.message
                            if isinstance(exc, AppException)
                            else "Invalid UTF-8 encoding."
                        )
                        operational_errors.append(
                            f"Dependency '{neighbor.relative_path}' unreadable: {msg}"
                        )
                        continue
                    total_bytes += len(n_bytes)
                    source_by_file_id[nid] = n_src

            graph_findings, _ = self._graph.analyze_dependencies(
                all_active_files,
                source_by_file_id,
                target_file_ids={pf.id for pf in target_files} if requested_ids is not None else None,
                is_full_project=(requested_ids is None),
                tsconfig_text=tsconfig_text,
            )
            target_id_set = {pf.id for pf in target_files}
            for fid, g_items in graph_findings.items():
                if fid not in target_id_set:
                    continue
                bucket = findings_by_file_id.setdefault(fid, [])
                for g_item in g_items:
                    if not self._is_duplicate_finding(bucket, g_item):
                        bucket.append(g_item)

        # Run Gemini selectively after static analysis
        gemini_status = "not_requested"
        gemini_error: Optional[str] = None
        if use_gemini:
            gemini_by_rel, gemini_status, gemini_error = await self._gemini.analyze_files(
                files_for_gemini
            )
            rel_to_pf = {pf.relative_path: pf for pf in target_files}
            for rel_path, ai_findings in gemini_by_rel.items():
                pf = rel_to_pf.get(rel_path)
                if pf is None:
                    continue
                bucket = findings_by_file_id.setdefault(pf.id, [])
                for ai_item in ai_findings:
                    if not self._is_duplicate_finding(bucket, ai_item):
                        bucket.append(ai_item)

        completed_at = datetime.now(timezone.utc)
        total_findings = sum(len(items) for items in findings_by_file_id.values())

        has_partial_issue = bool(operational_errors) or (
            use_gemini and gemini_status in ("failed", "unavailable", "partial")
        )
        if files_scanned == 0 and operational_errors:
            final_status = "failed"
        elif has_partial_issue:
            final_status = "partial"
        else:
            final_status = "completed"

        combined_errors = list(operational_errors)
        if gemini_error:
            combined_errors.append(gemini_error)
        error_summary = "; ".join(combined_errors)[:2000] if combined_errors else None

        scope_label = (
            f"selected file(s): {', '.join(pf.relative_path for pf in target_files[:3])}"
            + (f" (+{len(target_files) - 3} more)" if len(target_files) > 3 else "")
            if requested_ids is not None
            else "full project"
        )
        summary_text = (
            f"Scope: {scope_label}. Scanned {files_scanned} file(s), found {total_findings} issue(s). "
            f"Gemini status: {gemini_status}."
        )

        try:
            analysis = CodeAnalysis(
                project_id=project_id,
                status=final_status,
                trigger_source="selected_file" if requested_ids is not None else "manual",
                gemini_status=gemini_status,
                error_message=error_summary,
                summary=summary_text,
                total_files_scanned=files_scanned,
                total_findings=total_findings,
                started_at=started_at,
                completed_at=completed_at,
            )
            db.add(analysis)
            db.flush()

            for pf in target_files:
                if pf.id in findings_by_file_id:
                    pf.last_analyzed_at = completed_at
                    for item in findings_by_file_id[pf.id]:
                        db.add(
                            BugFinding(
                                analysis_id=analysis.id,
                                project_file_id=pf.id,
                                title=item.title,
                                description=item.description,
                                severity=item.severity,
                                category=item.category,
                                rule_id=item.rule_id,
                                detection_source=item.detection_source,
                                suggested_resolution=item.suggested_resolution,
                                line_start=item.line_start,
                                line_end=item.line_end,
                                column_number=item.column_number,
                                confidence=item.confidence,
                                status="open",
                            )
                        )

            db.commit()
            db.refresh(analysis)
            return analysis
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Failed to persist CodeAnalysis for project %s: %s", project_id, exc)
            raise AppException(
                message="Failed to persist code analysis results.",
                code="DATABASE_ERROR",
                status_code=500,
            ) from exc
