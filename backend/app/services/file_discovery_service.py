"""Safe recursive project file discovery and SQLite indexing service."""

import hashlib
import os
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Optional

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.models.project_file import ProjectFile
from app.schemas.domain import FileScanResponse
from app.services.domain_service import DomainService
from app.services.path_security import PathSecurityService, is_symlink_or_reparse_point

logger = get_logger(__name__)


class FileDiscoveryService:
    """Discovers and indexes supported source files safely within workspace boundaries."""

    def __init__(self, settings: Settings, path_security: PathSecurityService) -> None:
        self._settings = settings
        self._path_security = path_security

    def scan_project_files(self, db: Session, project_id: int) -> FileScanResponse:
        """Scan a registered project's directory and synchronize ProjectFile metadata."""
        started = time.perf_counter()
        project = DomainService.get_project(db, project_id)
        project_root = self._path_security.validate_project_root(project.root_path)

        max_files = self._settings.max_scan_files
        max_file_bytes = self._settings.max_file_size_bytes

        total_discovered = 0
        excluded_files = 0
        failed_files = 0
        warnings: list[str] = []
        valid_entries: dict[str, dict[str, object]] = {}
        languages_found: set[str] = set()
        limit_reached = False

        dir_stack: list[Path] = [project_root]

        while dir_stack and not limit_reached:
            current_dir = dir_stack.pop()
            if is_symlink_or_reparse_point(current_dir):
                excluded_files += 1
                continue

            try:
                with os.scandir(current_dir) as it:
                    entries = sorted(it, key=lambda e: e.name.lower())
            except PermissionError:
                failed_files += 1
                rel_dir = current_dir.relative_to(project_root).as_posix()
                warnings.append(f"Permission denied scanning directory: {rel_dir or '.'}")
                continue
            except OSError:
                failed_files += 1
                continue

            for entry in entries:
                entry_path = Path(entry.path)
                if is_symlink_or_reparse_point(entry_path):
                    excluded_files += 1
                    continue

                try:
                    if entry.is_dir(follow_symlinks=False):
                        if self._path_security.is_excluded_dir(entry.name):
                            excluded_files += 1
                            continue
                        dir_stack.append(entry_path)
                        continue

                    if not entry.is_file(follow_symlinks=False):
                        excluded_files += 1
                        continue
                except OSError:
                    failed_files += 1
                    continue

                total_discovered += 1
                if len(valid_entries) >= max_files:
                    limit_reached = True
                    warnings.append(
                        f"Scan file limit ({max_files}) reached; remaining files were not indexed."
                    )
                    break

                raw_rel = entry_path.relative_to(project_root).as_posix()
                try:
                    rel_path = self._path_security.validate_relative_path(raw_rel)
                except AppException:
                    excluded_files += 1
                    continue

                if self._path_security.is_protected_file(rel_path):
                    excluded_files += 1
                    continue

                language = self._path_security.get_supported_language(rel_path)
                if language is None:
                    excluded_files += 1
                    continue

                try:
                    raw_bytes = self._path_security.safe_open_read_bytes(
                        project_root, rel_path, max_file_bytes
                    )
                except AppException as exc:
                    if exc.code in ("PROTECTED_PATH_FORBIDDEN", "SYMLINK_FORBIDDEN"):
                        excluded_files += 1
                    else:
                        failed_files += 1
                        warnings.append(f"{rel_path}: {exc.message}")
                    continue

                # Reject binary files and non-UTF-8 content
                if b"\x00" in raw_bytes:
                    failed_files += 1
                    warnings.append(f"{rel_path}: Binary content (null byte) rejected.")
                    continue
                try:
                    raw_bytes.decode("utf-8")
                except UnicodeDecodeError:
                    failed_files += 1
                    warnings.append(f"{rel_path}: Non-UTF-8 encoding rejected.")
                    continue

                try:
                    stat_res = entry.stat(follow_symlinks=False)
                except OSError:
                    failed_files += 1
                    warnings.append(
                        f"{rel_path}: File disappeared or became inaccessible during metadata lookup."
                    )
                    continue

                sha256 = hashlib.sha256(raw_bytes).hexdigest()
                posix = PurePosixPath(rel_path)
                languages_found.add(language)
                valid_entries[rel_path] = {
                    "file_name": posix.name,
                    "extension": posix.suffix.lower(),
                    "language": language,
                    "size_bytes": len(raw_bytes),
                    "sha256_hash": sha256,
                    "last_modified_at": datetime.fromtimestamp(
                        stat_res.st_mtime, tz=timezone.utc
                    ),
                }

        # Synchronize with SQLite
        now = datetime.now(timezone.utc)
        newly_added = 0
        updated_files = 0
        unchanged_files = 0
        removed_files = 0

        try:
            existing_rows = list(
                db.scalars(
                    select(ProjectFile).where(ProjectFile.project_id == project_id)
                ).all()
            )
            existing_by_path = {row.relative_path: row for row in existing_rows}

            for rel_path, meta in valid_entries.items():
                existing = existing_by_path.get(rel_path)
                if existing is None:
                    db.add(
                        ProjectFile(
                            project_id=project_id,
                            relative_path=rel_path,
                            file_name=str(meta["file_name"]),
                            extension=str(meta["extension"]),
                            language=str(meta["language"]),
                            size_bytes=int(meta["size_bytes"]),  # type: ignore[arg-type]
                            sha256_hash=str(meta["sha256_hash"]),
                            last_modified_at=meta["last_modified_at"],  # type: ignore[arg-type]
                            indexed_at=now,
                            status="active",
                        )
                    )
                    newly_added += 1
                else:
                    changed = (
                        existing.sha256_hash != meta["sha256_hash"]
                        or existing.size_bytes != meta["size_bytes"]
                        or existing.status != "active"
                    )
                    if changed:
                        existing.file_name = str(meta["file_name"])
                        existing.extension = str(meta["extension"])
                        existing.language = str(meta["language"])
                        existing.size_bytes = int(meta["size_bytes"])  # type: ignore[arg-type]
                        existing.sha256_hash = str(meta["sha256_hash"])
                        existing.last_modified_at = meta["last_modified_at"]  # type: ignore[arg-type]
                        existing.indexed_at = now
                        existing.status = "active"
                        updated_files += 1
                    else:
                        unchanged_files += 1

            for rel_path, existing in existing_by_path.items():
                if rel_path not in valid_entries and existing.status != "removed":
                    existing.status = "removed"
                    removed_files += 1

            db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Database error during file scan for project %s: %s", project_id, exc)
            raise AppException(
                message="Failed to persist indexed project files.",
                code="DATABASE_ERROR",
                status_code=500,
            ) from exc

        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        scan_status = "partial" if (failed_files > 0 or limit_reached) else "completed"

        return FileScanResponse(
            project_id=project_id,
            status=scan_status,  # type: ignore[arg-type]
            total_discovered=total_discovered,
            indexed_files=len(valid_entries),
            newly_added=newly_added,
            updated_files=updated_files,
            unchanged_files=unchanged_files,
            removed_files=removed_files,
            excluded_files=excluded_files,
            failed_files=failed_files,
            scan_duration_ms=duration_ms,
            supported_languages=sorted(languages_found),
            warnings=warnings[:20],
        )
