"""Storage abstraction supporting local workspaces and private Supabase Storage."""

import hashlib
from pathlib import PurePosixPath
from typing import Optional
from urllib.parse import quote, unquote

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.models.project import Project
from app.models.project_file import ProjectFile
from app.services.path_security import PathSecurityService

logger = get_logger(__name__)


def build_storage_object_key(
    owner_id: Optional[int], project_id: int, relative_path: str
) -> str:
    """Build a traversal-safe, owner-scoped object key for Supabase Storage."""
    raw = (relative_path or "").replace("\\", "/").strip()
    decoded = unquote(raw).replace("\\", "/").strip()
    if (
        not raw
        or "\x00" in raw
        or "\x00" in decoded
        or raw.startswith("/")
        or decoded.startswith("/")
    ):
        raise AppException(
            message="Invalid relative path for storage object.",
            code="INVALID_PATH",
            status_code=400,
        )
    parts = PurePosixPath(raw).parts
    decoded_parts = PurePosixPath(decoded).parts
    if (
        not parts
        or any(part in ("", ".", "..") for part in parts)
        or any(part in ("", ".", "..") for part in decoded_parts)
    ):
        raise AppException(
            message="Path traversal is not permitted in storage keys.",
            code="PATH_TRAVERSAL_REJECTED",
            status_code=403,
        )
    owner_seg = str(owner_id) if owner_id is not None else "0"
    clean_rel = "/".join(parts)
    return f"users/{owner_seg}/projects/{project_id}/{clean_rel}"


class StorageService:
    """Facade over local filesystem workspaces and private Supabase Storage."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._backend = (settings.storage_backend or "local").strip().lower()
        self._supabase_url = (settings.supabase_url or "").strip().rstrip("/")
        self._service_key = (settings.supabase_service_role_key or "").strip()
        self._bucket = (settings.supabase_storage_bucket or "fixmate-workspaces").strip()
        self._timeout = float(settings.supabase_storage_timeout_seconds)

        if self._backend not in ("local", "supabase"):
            raise ValueError("STORAGE_BACKEND must be 'local' or 'supabase'.")
        if self._backend == "supabase" and (not self._supabase_url or not self._service_key):
            raise RuntimeError(
                "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required when STORAGE_BACKEND=supabase."
            )

    @property
    def is_remote(self) -> bool:
        return self._backend == "supabase"

    def _headers(self, extra: Optional[dict[str, str]] = None) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self._service_key}",
            "apikey": self._service_key,
        }
        if extra:
            headers.update(extra)
        return headers

    def _object_url(self, key: str) -> str:
        encoded_bucket = quote(self._bucket, safe="")
        encoded_key = quote(key, safe="/")
        return f"{self._supabase_url}/storage/v1/object/{encoded_bucket}/{encoded_key}"

    def upload_bytes(
        self,
        owner_id: Optional[int],
        project_id: int,
        relative_path: str,
        content_bytes: bytes,
    ) -> Optional[str]:
        """Upload file bytes to private Supabase Storage (no-op in local mode)."""
        if not self.is_remote:
            return None
        if len(content_bytes) > self._settings.max_file_size_bytes:
            raise AppException(
                message="File exceeds configured maximum storage size.",
                code="FILE_TOO_LARGE",
                status_code=413,
            )

        key = build_storage_object_key(owner_id, project_id, relative_path)
        try:
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.post(
                    self._object_url(key),
                    headers=self._headers(
                        {
                            "Content-Type": "application/octet-stream",
                            "x-upsert": "true",
                        }
                    ),
                    content=content_bytes,
                )
        except httpx.HTTPError as exc:
            logger.warning("Remote storage upload failed for project=%s: %s", project_id, type(exc).__name__)
            raise AppException(
                message="Remote storage service is unreachable during upload.",
                code="STORAGE_UNAVAILABLE",
                status_code=503,
            ) from exc

        if resp.status_code not in (200, 201):
            logger.warning(
                "Remote storage upload rejected for project=%s status=%s",
                project_id,
                resp.status_code,
            )
            raise AppException(
                message="Failed to persist project file to remote storage.",
                code="STORAGE_UPLOAD_FAILED",
                status_code=502,
            )
        return key

    def download_bytes(
        self,
        owner_id: Optional[int],
        project_id: int,
        relative_path: str,
    ) -> bytes:
        """Download file bytes from private Supabase Storage."""
        key = build_storage_object_key(owner_id, project_id, relative_path)
        try:
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.get(self._object_url(key), headers=self._headers())
        except httpx.HTTPError as exc:
            logger.warning("Remote storage download failed for project=%s: %s", project_id, type(exc).__name__)
            raise AppException(
                message="Remote storage service is unreachable during download.",
                code="STORAGE_UNAVAILABLE",
                status_code=503,
            ) from exc

        if resp.status_code == 404:
            raise AppException(
                message=f"Stored object not found for '{relative_path}'.",
                code="STORAGE_OBJECT_NOT_FOUND",
                status_code=404,
            )
        if resp.status_code != 200:
            raise AppException(
                message="Failed to retrieve project file from remote storage.",
                code="STORAGE_DOWNLOAD_FAILED",
                status_code=502,
            )
        return resp.content

    def list_project_objects(self, owner_id: Optional[int], project_id: int) -> list[str]:
        """List stored object names for a project prefix in Supabase Storage."""
        if not self.is_remote:
            return []
        owner_seg = str(owner_id) if owner_id is not None else "0"
        prefix = f"users/{owner_seg}/projects/{project_id}"
        list_url = f"{self._supabase_url}/storage/v1/object/list/{quote(self._bucket, safe='')}"
        try:
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.post(
                    list_url,
                    headers=self._headers({"Content-Type": "application/json"}),
                    json={"prefix": prefix, "limit": 1000, "offset": 0},
                )
        except httpx.HTTPError as exc:
            raise AppException(
                message="Remote storage service is unreachable while listing files.",
                code="STORAGE_UNAVAILABLE",
                status_code=503,
            ) from exc

        if resp.status_code != 200:
            raise AppException(
                message="Failed to list project files in remote storage.",
                code="STORAGE_LIST_FAILED",
                status_code=502,
            )
        items = resp.json() if isinstance(resp.json(), list) else []
        return [str(item["name"]) for item in items if isinstance(item, dict) and item.get("name")]

    def delete_object(
        self,
        owner_id: Optional[int],
        project_id: int,
        relative_path: str,
        *,
        strict: bool = True,
    ) -> None:
        """Delete a single stored object from Supabase Storage (no-op in local mode)."""
        if not self.is_remote:
            return
        key = build_storage_object_key(owner_id, project_id, relative_path)
        try:
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.delete(self._object_url(key), headers=self._headers())
        except httpx.HTTPError as exc:
            logger.warning("Remote storage delete failed for project=%s: %s", project_id, type(exc).__name__)
            if strict:
                raise AppException(
                    message="Remote storage service is unreachable during deletion.",
                    code="STORAGE_UNAVAILABLE",
                    status_code=503,
                ) from exc
            return
        if resp.status_code not in (200, 204, 404):
            logger.warning(
                "Remote storage delete returned status=%s for project=%s",
                resp.status_code,
                project_id,
            )
            if strict:
                raise AppException(
                    message="Failed to delete project file from remote storage.",
                    code="STORAGE_DELETE_FAILED",
                    status_code=502,
                )

    def hydrate_local_workspace(
        self,
        db: Session,
        project: Project,
        path_security: PathSecurityService,
        *,
        relative_paths: Optional[list[str]] = None,
    ) -> None:
        """Ensure ephemeral local workspace matches active project files in Supabase Storage."""
        if not self.is_remote:
            return
        project_root = path_security.validate_project_root(project.root_path)
        project_root.mkdir(parents=True, exist_ok=True)

        files = list(
            db.scalars(
                select(ProjectFile).where(
                    ProjectFile.project_id == project.id,
                    ProjectFile.status == "active",
                )
            ).all()
        )
        expected_sha_by_rel = {
            pf.relative_path: (pf.sha256_hash or "").strip().lower()
            for pf in files
        }
        targets = relative_paths if relative_paths is not None else [pf.relative_path for pf in files]

        for rel_path in targets:
            decoded_rel = unquote((rel_path or "").replace("\\", "/")).strip()
            if ".." in PurePosixPath(decoded_rel).parts:
                raise AppException(
                    message="Path traversal is not permitted in workspace hydration.",
                    code="PATH_TRAVERSAL_FORBIDDEN",
                    status_code=400,
                )
            safe_rel = path_security.validate_relative_path(rel_path)
            target_file = project_root / safe_rel
            expected_sha = expected_sha_by_rel.get(safe_rel, "")
            has_expected_sha = len(expected_sha) == 64

            if target_file.exists() or target_file.is_symlink():
                local_bytes = path_security.safe_open_read_bytes(
                    project_root,
                    safe_rel,
                    self._settings.max_file_size_bytes,
                )
                local_sha = hashlib.sha256(local_bytes).hexdigest()
                if has_expected_sha and local_sha == expected_sha:
                    continue

                raw = self.download_bytes(project.owner_id, project.id, safe_rel)
                if len(raw) > self._settings.max_file_size_bytes:
                    raise AppException(
                        message="Remote file exceeds configured maximum storage size.",
                        code="FILE_TOO_LARGE",
                        status_code=413,
                    )
                if has_expected_sha and hashlib.sha256(raw).hexdigest() != expected_sha:
                    raise AppException(
                        message=f"Remote content for '{safe_rel}' failed SHA-256 integrity verification.",
                        code="STORAGE_INTEGRITY_ERROR",
                        status_code=502,
                    )
                path_security.safe_atomic_update_file(
                    project_root,
                    safe_rel,
                    raw,
                    self._settings.max_file_size_bytes,
                )
                continue

            raw = self.download_bytes(project.owner_id, project.id, safe_rel)
            if len(raw) > self._settings.max_file_size_bytes:
                raise AppException(
                    message="Remote file exceeds configured maximum storage size.",
                    code="FILE_TOO_LARGE",
                    status_code=413,
                )
            if has_expected_sha and hashlib.sha256(raw).hexdigest() != expected_sha:
                raise AppException(
                    message=f"Remote content for '{safe_rel}' failed SHA-256 integrity verification.",
                    code="STORAGE_INTEGRITY_ERROR",
                    status_code=502,
                )
            path_security.safe_write_new_file(
                project_root,
                safe_rel,
                raw,
                self._settings.max_file_size_bytes,
            )
