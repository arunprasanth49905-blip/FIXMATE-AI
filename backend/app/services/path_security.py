"""Centralized filesystem security service for Phase 3 workspace & file access."""

import os
import re
import stat
import tempfile
import uuid
from pathlib import Path, PurePosixPath
from typing import Optional

from app.core.config import Settings
from app.core.exceptions import AppException

_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)

EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "env",
        "node_modules",
        "__pycache__",
        ".idea",
        ".vscode",
        "backups",
        "dist",
        "build",
        "out",
        ".next",
        ".nuxt",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "coverage",
        "htmlcov",
    }
)

_PROTECTED_EXACT_NAMES = frozenset(
    {
        ".env",
        ".npmrc",
        ".pypirc",
        ".netrc",
        "id_rsa",
        "id_ed25519",
        "id_ecdsa",
    }
)

_PROTECTED_EXTENSIONS = frozenset(
    {
        ".pem",
        ".key",
        ".p12",
        ".pfx",
        ".crt",
        ".cer",
        ".der",
        ".db",
        ".sqlite",
        ".sqlite3",
        ".db-journal",
        ".db-wal",
        ".log",
        ".tmp",
    }
)

SUPPORTED_EXTENSIONS: dict[str, str] = {
    ".py": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
}

MANAGED_FILE_LANGUAGES: dict[str, str] = {
    **SUPPORTED_EXTENSIONS,
    ".md": "Markdown",
    ".txt": "Text",
    ".json": "JSON",
}

_FILE_ATTRIBUTE_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)


def is_symlink_or_reparse_point(path: Path) -> bool:
    """Return True if path is a POSIX symlink or Windows symlink/junction/reparse point."""
    try:
        st = os.lstat(path)
    except OSError:
        return False

    if stat.S_ISLNK(st.st_mode):
        return True

    attrs = getattr(st, "st_file_attributes", 0)
    if attrs and (attrs & _FILE_ATTRIBUTE_REPARSE_POINT):
        return True

    return False


def _has_forbidden_raw_syntax(raw_path: str) -> Optional[str]:
    """Check raw path string for null bytes, UNC/device prefixes, ADS, and control chars."""
    if not raw_path or not raw_path.strip():
        return "Path must not be empty."
    if "\x00" in raw_path:
        return "Path contains forbidden null bytes."
    if any(ord(ch) < 32 for ch in raw_path):
        return "Path contains forbidden control characters."

    normalized_slashes = raw_path.replace("\\", "/")
    if normalized_slashes.startswith("//"):
        return "UNC and network paths are not permitted."
    if raw_path.startswith("\\\\?\\") or raw_path.startswith("\\\\.\\"):
        return "Extended Windows device paths are not permitted."

    # Check Alternate Data Streams (colon outside Windows drive prefix like C:\)
    colon_idx = raw_path.find(":")
    if colon_idx != -1:
        is_drive_prefix = colon_idx == 1 and raw_path[0].isalpha()
        if not is_drive_prefix:
            return "Alternate data streams and unexpected colons are not permitted."
        if ":" in raw_path[2:]:
            return "Alternate data streams are not permitted."
        if len(raw_path) == 2 or raw_path[2] not in ("\\", "/"):
            return "Drive-relative Windows paths are not permitted."

    return None


def _check_reserved_windows_names(parts: tuple[str, ...]) -> Optional[str]:
    """Reject Windows reserved device names in any path component."""
    for part in parts:
        if not part or part in (".", ".."):
            continue
        stem = part.split(".", 1)[0].upper()
        if stem in _WINDOWS_RESERVED_NAMES:
            return f"Path uses a reserved Windows device name: '{part}'."
    return None


def _is_broad_root(path: Path) -> bool:
    """Reject filesystem roots like '/' or 'C:\\' as workspace roots."""
    resolved = Path(os.path.realpath(path))
    return resolved == resolved.parent


def _is_within_directory(target: Path, base: Path) -> bool:
    """Component-aware containment check accounting for Windows case-insensitivity."""
    target_norm = Path(os.path.normcase(os.path.abspath(str(target))))
    base_norm = Path(os.path.normcase(os.path.abspath(str(base))))
    try:
        return target_norm.is_relative_to(base_norm)
    except ValueError:
        return False


class PathSecurityService:
    """Enforces workspace containment, symlink/junction rejection, and safe file reads."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def ensure_default_workspace(self) -> Optional[Path]:
        """Create the default workspace directory only if configured and safe."""
        default_dir = self._settings.default_workspace_dir
        configured = [os.path.normcase(os.path.abspath(r)) for r in self._settings.allowed_workspace_roots]
        if os.path.normcase(os.path.abspath(str(default_dir))) not in configured:
            return None

        if default_dir.exists():
            if is_symlink_or_reparse_point(default_dir) or not default_dir.is_dir():
                raise AppException(
                    message="Configured default workspace path is unsafe or not a directory.",
                    code="INVALID_WORKSPACE_ROOT",
                    status_code=500,
                )
            return Path(os.path.realpath(default_dir))

        if _has_forbidden_raw_syntax(str(default_dir)):
            raise AppException(
                message="Configured default workspace path has invalid syntax.",
                code="INVALID_WORKSPACE_ROOT",
                status_code=500,
            )
        default_dir.mkdir(parents=True, exist_ok=True)
        return Path(os.path.realpath(default_dir))

    def get_validated_workspace_roots(self) -> list[Path]:
        """Validate and canonicalize all configured ALLOWED_WORKSPACE_ROOTS."""
        roots = self._settings.allowed_workspace_roots
        if not roots:
            raise AppException(
                message="No ALLOWED_WORKSPACE_ROOTS are configured.",
                code="WORKSPACE_NOT_CONFIGURED",
                status_code=500,
            )

        validated: list[Path] = []
        for raw_root in roots:
            err = _has_forbidden_raw_syntax(raw_root)
            if err:
                raise AppException(
                    message=f"Invalid workspace root configuration: {err}",
                    code="INVALID_WORKSPACE_ROOT",
                    status_code=500,
                )

            candidate = Path(raw_root)
            if not candidate.is_absolute():
                raise AppException(
                    message="Configured workspace roots must be absolute paths.",
                    code="INVALID_WORKSPACE_ROOT",
                    status_code=500,
                )

            if not candidate.exists():
                raise AppException(
                    message="Configured workspace root does not exist.",
                    code="INVALID_WORKSPACE_ROOT",
                    status_code=500,
                )

            if is_symlink_or_reparse_point(candidate):
                raise AppException(
                    message="Configured workspace root must not be a symlink or junction.",
                    code="INVALID_WORKSPACE_ROOT",
                    status_code=500,
                )

            if not candidate.is_dir():
                raise AppException(
                    message="Configured workspace root is not a directory.",
                    code="INVALID_WORKSPACE_ROOT",
                    status_code=500,
                )

            canonical = Path(os.path.realpath(candidate))
            if _is_broad_root(canonical):
                raise AppException(
                    message="Filesystem root directories cannot be used as workspace roots.",
                    code="INVALID_WORKSPACE_ROOT",
                    status_code=500,
                )

            if not os.access(canonical, os.R_OK):
                raise AppException(
                    message="Configured workspace root is not readable.",
                    code="INVALID_WORKSPACE_ROOT",
                    status_code=500,
                )

            validated.append(canonical)

        return validated

    def validate_project_root(self, raw_path: str) -> Path:
        """Canonicalize and validate a user-supplied project root against workspace boundaries."""
        err = _has_forbidden_raw_syntax(raw_path)
        if err:
            raise AppException(message=err, code="INVALID_PATH", status_code=400)

        candidate = Path(raw_path.strip())
        if ".." in candidate.parts:
            raise AppException(
                message="Path traversal ('..') is not permitted in project root path.",
                code="PATH_TRAVERSAL_FORBIDDEN",
                status_code=400,
            )

        if not candidate.is_absolute():
            raise AppException(
                message="Project root path must be an absolute path inside an allowed workspace.",
                code="INVALID_PATH",
                status_code=400,
            )

        reserved_err = _check_reserved_windows_names(candidate.parts)
        if reserved_err:
            raise AppException(message=reserved_err, code="INVALID_PATH", status_code=400)

        workspace_roots = self.get_validated_workspace_roots()

        if not candidate.exists():
            raise AppException(
                message="Project root directory does not exist.",
                code="PROJECT_ROOT_NOT_FOUND",
                status_code=400,
            )

        # Check every component from the matching workspace root down to candidate for links
        matching_ws: Optional[Path] = None
        for ws in workspace_roots:
            if _is_within_directory(candidate, ws):
                matching_ws = ws
                break

        if matching_ws is None:
            raise AppException(
                message="Project root path is outside the allowed workspace boundaries.",
                code="WORKSPACE_BOUNDARY_VIOLATION",
                status_code=403,
            )

        # Walk intermediate components before canonicalization to block symlink/junction escapes
        rel_from_ws = Path(os.path.normcase(os.path.abspath(str(candidate)))).relative_to(
            Path(os.path.normcase(os.path.abspath(str(matching_ws))))
        )
        current = matching_ws
        for part in rel_from_ws.parts:
            current = current / part
            if is_symlink_or_reparse_point(current):
                raise AppException(
                    message="Symbolic links and junctions are not permitted in project paths.",
                    code="SYMLINK_FORBIDDEN",
                    status_code=403,
                )

        if not candidate.is_dir():
            raise AppException(
                message="Project root path must be a directory.",
                code="INVALID_PATH",
                status_code=400,
            )

        canonical = Path(os.path.realpath(candidate))
        if not any(_is_within_directory(canonical, ws) for ws in workspace_roots):
            raise AppException(
                message="Resolved project path escapes the allowed workspace boundaries.",
                code="WORKSPACE_BOUNDARY_VIOLATION",
                status_code=403,
            )

        return canonical

    def ensure_managed_project_root(self, raw_path: str) -> Path:
        """Safely validate and recreate a missing project directory inside an allowed workspace root."""
        err = _has_forbidden_raw_syntax(raw_path)
        if err:
            raise AppException(message=err, code="INVALID_PATH", status_code=400)

        candidate = Path(raw_path.strip())
        if ".." in candidate.parts:
            raise AppException(
                message="Path traversal ('..') is not permitted in project root path.",
                code="PATH_TRAVERSAL_FORBIDDEN",
                status_code=400,
            )

        if not candidate.is_absolute():
            raise AppException(
                message="Project root path must be an absolute path inside an allowed workspace.",
                code="INVALID_PATH",
                status_code=400,
            )

        reserved_err = _check_reserved_windows_names(candidate.parts)
        if reserved_err:
            raise AppException(message=reserved_err, code="INVALID_PATH", status_code=400)

        self.ensure_default_workspace()
        workspace_roots = self.get_validated_workspace_roots()

        matching_ws: Optional[Path] = None
        for ws in workspace_roots:
            if _is_within_directory(candidate, ws):
                matching_ws = ws
                break

        if matching_ws is None:
            raise AppException(
                message="Project root path is outside the allowed workspace boundaries.",
                code="WORKSPACE_BOUNDARY_VIOLATION",
                status_code=403,
            )

        rel_from_ws = Path(os.path.normcase(os.path.abspath(str(candidate)))).relative_to(
            Path(os.path.normcase(os.path.abspath(str(matching_ws))))
        )
        current = matching_ws
        for part in rel_from_ws.parts:
            current = current / part
            if is_symlink_or_reparse_point(current):
                raise AppException(
                    message="Symbolic links and junctions are not permitted in project paths.",
                    code="SYMLINK_FORBIDDEN",
                    status_code=403,
                )
            if current.exists() and not current.is_dir():
                raise AppException(
                    message="Project root path must be a directory.",
                    code="INVALID_PATH",
                    status_code=400,
                )

        if not candidate.exists():
            candidate.mkdir(parents=True, exist_ok=True)

        return self.validate_project_root(str(candidate))

    def validate_relative_path(self, raw_rel_path: str) -> str:
        """Validate and normalize a relative file path inside a project."""
        err = _has_forbidden_raw_syntax(raw_rel_path)
        if err:
            raise AppException(message=err, code="INVALID_PATH", status_code=400)

        cleaned = raw_rel_path.strip().replace("\\", "/")
        if cleaned.startswith("/") or ":" in cleaned:
            raise AppException(
                message="Relative file path must not be absolute or contain drive letters.",
                code="INVALID_PATH",
                status_code=400,
            )

        posix = PurePosixPath(cleaned)
        parts = posix.parts
        if not parts or any(part in ("", ".", "..") for part in parts):
            raise AppException(
                message="Relative file path contains invalid or traversal ('..') segments.",
                code="PATH_TRAVERSAL_FORBIDDEN",
                status_code=400,
            )

        reserved_err = _check_reserved_windows_names(parts)
        if reserved_err:
            raise AppException(message=reserved_err, code="INVALID_PATH", status_code=400)

        return posix.as_posix()

    def resolve_safe_file(self, project_root: Path, relative_path: str) -> Path:
        """Resolve a relative file inside a validated project_root without following links."""
        safe_root = self.validate_project_root(str(project_root))
        safe_rel = self.validate_relative_path(relative_path)

        if self.is_protected_file(safe_rel):
            raise AppException(
                message="Access to protected or sensitive files is forbidden.",
                code="PROTECTED_PATH_FORBIDDEN",
                status_code=403,
            )

        current = safe_root
        for part in PurePosixPath(safe_rel).parts:
            if part in EXCLUDED_DIRS:
                raise AppException(
                    message="Access to excluded directories is forbidden.",
                    code="PROTECTED_PATH_FORBIDDEN",
                    status_code=403,
                )
            current = current / part
            if not current.exists():
                raise AppException(
                    message="Target file does not exist.",
                    code="FILE_NOT_FOUND",
                    status_code=404,
                )
            if is_symlink_or_reparse_point(current):
                raise AppException(
                    message="Symbolic links and junctions are not permitted.",
                    code="SYMLINK_FORBIDDEN",
                    status_code=403,
                )

        if not current.is_file():
            raise AppException(
                message="Target path is not a regular file.",
                code="INVALID_FILE_TYPE",
                status_code=400,
            )

        canonical_target = Path(os.path.realpath(current))
        if not _is_within_directory(canonical_target, safe_root):
            raise AppException(
                message="Resolved file path escapes the project workspace.",
                code="WORKSPACE_BOUNDARY_VIOLATION",
                status_code=403,
            )

        return canonical_target

    def safe_open_read_bytes(
        self, project_root: Path, relative_path: str, max_bytes: int
    ) -> bytes:
        """
        Safely read a regular file up to max_bytes, revalidating immediately before open.

        Note on residual TOCTOU: on Windows without O_NOFOLLOW, a local attacker with
        concurrent write access to the workspace could theoretically swap a file between
        lstat/reparse verification and os.open; we minimize this window by re-checking
        immediately before open and verifying fstat(fd) is a regular file.
        """
        target = self.resolve_safe_file(project_root, relative_path)
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)

        try:
            fd = os.open(target, flags)
        except PermissionError as exc:
            raise AppException(
                message="Permission denied while reading file.",
                code="PERMISSION_DENIED",
                status_code=403,
            ) from exc
        except OSError as exc:
            raise AppException(
                message="Failed to open target file safely.",
                code="FILE_READ_ERROR",
                status_code=400,
            ) from exc

        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise AppException(
                    message="Target is not a regular file.",
                    code="INVALID_FILE_TYPE",
                    status_code=400,
                )
            if st.st_size > max_bytes:
                raise AppException(
                    message=f"File exceeds maximum allowed size of {max_bytes} bytes.",
                    code="FILE_TOO_LARGE",
                    status_code=400,
                )
            with os.fdopen(fd, "rb") as handle:
                fd = -1  # ownership transferred to fdopen
                data = handle.read(max_bytes + 1)
                if len(data) > max_bytes:
                    raise AppException(
                        message=f"File exceeds maximum allowed size of {max_bytes} bytes.",
                        code="FILE_TOO_LARGE",
                        status_code=400,
                    )
                return data
        finally:
            if fd != -1:
                os.close(fd)

    @staticmethod
    def is_excluded_dir(dir_name: str) -> bool:
        return dir_name.lower() in EXCLUDED_DIRS

    @staticmethod
    def is_protected_file(rel_path: str) -> bool:
        posix = PurePosixPath(rel_path.replace("\\", "/"))
        name_lower = posix.name.lower()

        for part in posix.parts[:-1]:
            if part.lower() in EXCLUDED_DIRS:
                return True

        if name_lower in _PROTECTED_EXACT_NAMES or name_lower.startswith(".env."):
            return True

        suffix = posix.suffix.lower()
        if suffix in _PROTECTED_EXTENSIONS:
            return True

        # Specific credential file naming patterns (without blocking ordinary code like config.py)
        if suffix in (".json", ".yaml", ".yml", ".toml", ".ini", ".txt"):
            if "credential" in name_lower or "secret" in name_lower or "private_key" in name_lower:
                return True

        return False

    @staticmethod
    def get_supported_language(rel_path: str) -> Optional[str]:
        suffix = PurePosixPath(rel_path.replace("\\", "/")).suffix.lower()
        return SUPPORTED_EXTENSIONS.get(suffix)

    @staticmethod
    def get_managed_file_language(rel_path: str) -> Optional[str]:
        suffix = PurePosixPath(rel_path.replace("\\", "/")).suffix.lower()
        return MANAGED_FILE_LANGUAGES.get(suffix)

    def create_managed_workspace(self, project_name: str) -> Path:
        """Create an isolated, unique managed directory inside the primary workspace root."""
        self.ensure_default_workspace()
        roots = self.get_validated_workspace_roots()
        base_root = roots[0]

        slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", project_name.strip()).strip("-").lower()[:40]
        if not slug:
            slug = "project"

        for _ in range(5):
            dir_name = f"{slug}-{uuid.uuid4().hex[:8]}"
            candidate = base_root / dir_name
            if not candidate.exists():
                candidate.mkdir(parents=False, exist_ok=False)
                return self.validate_project_root(str(candidate))

        raise AppException(
            message="Failed to allocate a unique managed workspace directory.",
            code="WORKSPACE_ALLOCATION_FAILED",
            status_code=500,
        )

    def safe_write_new_file(
        self,
        project_root: Path,
        relative_path: str,
        content_bytes: bytes,
        max_bytes: int,
    ) -> Path:
        """Safely create a new file inside a validated project_root without overwriting."""
        safe_root = self.validate_project_root(str(project_root))
        safe_rel = self.validate_relative_path(relative_path)

        if self.is_protected_file(safe_rel):
            raise AppException(
                message="Creating protected or sensitive files is forbidden.",
                code="PROTECTED_PATH_FORBIDDEN",
                status_code=403,
            )

        if self.get_managed_file_language(safe_rel) is None:
            raise AppException(
                message="Unsupported file extension. Allowed: .py, .js, .jsx, .ts, .tsx, .md, .txt, .json.",
                code="UNSUPPORTED_FILE_TYPE",
                status_code=400,
            )

        if len(content_bytes) > max_bytes:
            raise AppException(
                message=f"File exceeds maximum allowed size of {max_bytes} bytes.",
                code="FILE_TOO_LARGE",
                status_code=400,
            )

        if b"\x00" in content_bytes:
            raise AppException(
                message="Binary content (null bytes) is not permitted.",
                code="BINARY_FILE_FORBIDDEN",
                status_code=400,
            )

        try:
            content_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise AppException(
                message="File content must be valid UTF-8 text.",
                code="INVALID_ENCODING",
                status_code=400,
            ) from exc

        posix = PurePosixPath(safe_rel)
        current = safe_root
        for parent_part in posix.parts[:-1]:
            if parent_part.lower() in EXCLUDED_DIRS:
                raise AppException(
                    message="Creating files inside excluded directories is forbidden.",
                    code="PROTECTED_PATH_FORBIDDEN",
                    status_code=403,
                )
            current = current / parent_part
            if current.exists():
                if is_symlink_or_reparse_point(current) or not current.is_dir():
                    raise AppException(
                        message="Invalid or symlinked parent directory in project.",
                        code="SYMLINK_FORBIDDEN",
                        status_code=403,
                    )
            else:
                current.mkdir(parents=False, exist_ok=True)
                if is_symlink_or_reparse_point(current):
                    raise AppException(
                        message="Symbolic links and junctions are not permitted.",
                        code="SYMLINK_FORBIDDEN",
                        status_code=403,
                    )

        target = current / posix.name
        if target.exists() or is_symlink_or_reparse_point(target):
            raise AppException(
                message=f"File '{safe_rel}' already exists.",
                code="FILE_ALREADY_EXISTS",
                status_code=409,
            )

        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        try:
            fd = os.open(target, flags, 0o644)
        except FileExistsError as exc:
            raise AppException(
                message=f"File '{safe_rel}' already exists.",
                code="FILE_ALREADY_EXISTS",
                status_code=409,
            ) from exc
        except OSError as exc:
            raise AppException(
                message="Failed to create file in managed workspace.",
                code="FILE_WRITE_ERROR",
                status_code=500,
            ) from exc

        try:
            with os.fdopen(fd, "wb") as handle:
                fd = -1
                handle.write(content_bytes)
        finally:
            if fd != -1:
                os.close(fd)

        return Path(os.path.realpath(target))

    def safe_atomic_update_file(
        self,
        project_root: Path,
        relative_path: str,
        content_bytes: bytes,
        max_bytes: int,
    ) -> Path:
        """Safely validate and atomically replace an existing managed file's content."""
        target = self.resolve_safe_file(project_root, relative_path)

        if self.get_managed_file_language(relative_path) is None:
            raise AppException(
                message="Unsupported file extension. Allowed: .py, .js, .jsx, .ts, .tsx, .md, .txt, .json.",
                code="UNSUPPORTED_FILE_TYPE",
                status_code=400,
            )

        if len(content_bytes) > max_bytes:
            raise AppException(
                message=f"File exceeds maximum allowed size of {max_bytes} bytes.",
                code="FILE_TOO_LARGE",
                status_code=400,
            )

        if b"\x00" in content_bytes:
            raise AppException(
                message="Binary content (null bytes) is not permitted.",
                code="BINARY_FILE_FORBIDDEN",
                status_code=400,
            )

        try:
            content_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise AppException(
                message="File content must be valid UTF-8 text.",
                code="INVALID_ENCODING",
                status_code=400,
            ) from exc

        # Re-verify target is still not a symlink/reparse point right before atomic replace
        if is_symlink_or_reparse_point(target):
            raise AppException(
                message="Symbolic links and junctions are not permitted.",
                code="SYMLINK_FORBIDDEN",
                status_code=403,
            )

        tmp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=target.parent,
                prefix=".fixmate_tmp_",
                delete=False,
            ) as tmp_file:
                tmp_path = Path(tmp_file.name)
                tmp_file.write(content_bytes)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())

            os.replace(tmp_path, target)
            tmp_path = None
            return Path(os.path.realpath(target))
        except OSError as exc:
            raise AppException(
                message="Failed to atomically save file content.",
                code="FILE_WRITE_ERROR",
                status_code=500,
            ) from exc
        finally:
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
