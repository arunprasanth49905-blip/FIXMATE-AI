"""Comprehensive Phase 3.0 filesystem security tests."""

import os
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.exceptions import AppException
from app.services.path_security import PathSecurityService


def test_valid_project_root_and_case_insensitive_windows_path(
    unconfigured_settings: Settings, workspace_dir: Path
) -> None:
    proj = workspace_dir / "MyApp"
    proj.mkdir()
    service = PathSecurityService(unconfigured_settings)

    resolved = service.validate_project_root(str(proj).lower() if sys.platform == "win32" else str(proj))
    assert resolved == Path(os.path.realpath(proj))


@pytest.mark.parametrize(
    "bad_root",
    [
        "relative/path",
        "../outside",
        "C:drive_relative",
        "\\\\server\\share\\folder",
        "//server/share/folder",
        "\\\\?\\C:\\Windows",
        "C:\\Windows\\System32\\CON",
        "bad\x00path",
        "C:\\some\\path:stream",
    ],
)
def test_rejects_malformed_and_dangerous_project_roots(
    unconfigured_settings: Settings, bad_root: str
) -> None:
    service = PathSecurityService(unconfigured_settings)
    with pytest.raises(AppException) as exc:
        service.validate_project_root(bad_root)
    assert exc.value.status_code in (400, 403)


def test_rejects_project_root_outside_workspace_and_nonexistent(
    unconfigured_settings: Settings, tmp_path: Path
) -> None:
    outside = tmp_path / "outside_workspace"
    outside.mkdir()
    service = PathSecurityService(unconfigured_settings)

    with pytest.raises(AppException) as exc_out:
        service.validate_project_root(str(outside))
    assert exc_out.value.code == "WORKSPACE_BOUNDARY_VIOLATION"
    assert exc_out.value.status_code == 403

    missing = Path(unconfigured_settings.allowed_workspace_roots[0]) / "does_not_exist"
    with pytest.raises(AppException) as exc_missing:
        service.validate_project_root(str(missing))
    assert exc_missing.value.code == "PROJECT_ROOT_NOT_FOUND"


def test_rejects_broad_filesystem_root_as_workspace(tmp_path: Path) -> None:
    root_str = Path(tmp_path.anchor)
    bad_settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 't.db').as_posix()}",
        allowed_workspace_roots=[str(root_str)],
    )
    service = PathSecurityService(bad_settings)
    with pytest.raises(AppException) as exc:
        service.get_validated_workspace_roots()
    assert exc.value.code == "INVALID_WORKSPACE_ROOT"


@pytest.mark.parametrize(
    "bad_rel",
    [
        "../secret.py",
        "src/../../secret.py",
        "/etc/passwd",
        "C:\\Windows\\win.ini",
        "C:relative.py",
        "\\\\server\\share\\a.py",
        "src/CON.py",
        "src/nul",
        "src/file.py:ads",
        "bad\x00file.py",
    ],
)
def test_rejects_invalid_relative_paths(
    unconfigured_settings: Settings, bad_rel: str
) -> None:
    service = PathSecurityService(unconfigured_settings)
    with pytest.raises(AppException):
        service.validate_relative_path(bad_rel)


def test_protected_paths_and_ordinary_source_files(unconfigured_settings: Settings) -> None:
    service = PathSecurityService(unconfigured_settings)
    assert service.is_protected_file(".env") is True
    assert service.is_protected_file(".env.local") is True
    assert service.is_protected_file("backend/.env") is True
    assert service.is_protected_file(".git/config") is True
    assert service.is_protected_file("node_modules/pkg/index.js") is True
    assert service.is_protected_file("certs/private.key") is True
    assert service.is_protected_file("data/app.db") is True
    assert service.is_protected_file("config/credentials.json") is True

    # Ordinary source files must NOT be excluded
    assert service.is_protected_file("app/core/config.py") is False
    assert service.is_protected_file("src/settings.ts") is False
    assert service.is_protected_file("src/auth_helper.py") is False


def test_symlink_escape_blocked(unconfigured_settings: Settings, workspace_dir: Path, tmp_path: Path) -> None:
    proj = workspace_dir / "proj_symlink"
    proj.mkdir()
    outside_file = tmp_path / "outside_secret.py"
    outside_file.write_text("SECRET = '123'", encoding="utf-8")

    link_path = proj / "escape.py"
    try:
        os.symlink(outside_file, link_path)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"OS symlink creation unavailable: {exc}")

    service = PathSecurityService(unconfigured_settings)
    with pytest.raises(AppException) as exc:
        service.resolve_safe_file(proj, "escape.py")
    assert exc.value.code == "SYMLINK_FORBIDDEN"


def test_nested_symlink_dir_escape_blocked(
    unconfigured_settings: Settings, workspace_dir: Path, tmp_path: Path
) -> None:
    proj = workspace_dir / "proj_nested"
    proj.mkdir()
    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    (outside_dir / "leak.py").write_text("x = 1", encoding="utf-8")

    link_dir = proj / "sub"
    try:
        os.symlink(outside_dir, link_dir, target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"OS directory symlink creation unavailable: {exc}")

    service = PathSecurityService(unconfigured_settings)
    with pytest.raises(AppException) as exc:
        service.resolve_safe_file(proj, "sub/leak.py")
    assert exc.value.code == "SYMLINK_FORBIDDEN"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows junction test requires Windows")
def test_windows_junction_escape_blocked(
    unconfigured_settings: Settings, workspace_dir: Path, tmp_path: Path
) -> None:
    proj = workspace_dir / "proj_junction"
    proj.mkdir()
    outside_dir = tmp_path / "outside_junc_target"
    outside_dir.mkdir()
    (outside_dir / "target.py").write_text("x = 1", encoding="utf-8")

    junction_dir = proj / "junc"
    proc = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction_dir), str(outside_dir)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        pytest.skip(f"Windows junction creation unavailable: {proc.stderr}")

    service = PathSecurityService(unconfigured_settings)
    with pytest.raises(AppException) as exc:
        service.resolve_safe_file(proj, "junc/target.py")
    assert exc.value.code == "SYMLINK_FORBIDDEN"


def test_mocked_file_and_nested_dir_symlink_rejection(
    unconfigured_settings: Settings, workspace_dir: Path
) -> None:
    """Exercise symlink rejection logic via mocked os.lstat without requiring OS symlink privileges."""
    proj = workspace_dir / "proj_mock_sym"
    (proj / "sub").mkdir(parents=True)
    direct_file = proj / "escape.py"
    direct_file.write_text("x = 1", encoding="utf-8")
    nested_dir = proj / "sub"
    nested_file = nested_dir / "leak.py"
    nested_file.write_text("y = 2", encoding="utf-8")

    real_lstat = os.lstat
    service = PathSecurityService(unconfigured_settings)

    def fake_lstat_direct(path_arg, *args, **kwargs):
        if os.path.normcase(str(path_arg)) == os.path.normcase(str(direct_file)):
            return SimpleNamespace(st_mode=stat.S_IFLNK | 0o777, st_file_attributes=0)
        return real_lstat(path_arg, *args, **kwargs)

    with patch("app.services.path_security.os.lstat", side_effect=fake_lstat_direct):
        with pytest.raises(AppException) as exc_file:
            service.resolve_safe_file(proj, "escape.py")
        assert exc_file.value.code == "SYMLINK_FORBIDDEN"

    def fake_lstat_nested(path_arg, *args, **kwargs):
        if os.path.normcase(str(path_arg)) == os.path.normcase(str(nested_dir)):
            return SimpleNamespace(st_mode=stat.S_IFLNK | 0o777, st_file_attributes=0)
        return real_lstat(path_arg, *args, **kwargs)

    with patch("app.services.path_security.os.lstat", side_effect=fake_lstat_nested):
        with pytest.raises(AppException) as exc_dir:
            service.resolve_safe_file(proj, "sub/leak.py")
        assert exc_dir.value.code == "SYMLINK_FORBIDDEN"


def test_safe_open_read_bytes_handles_permission_error(
    unconfigured_settings: Settings, workspace_dir: Path
) -> None:
    proj = workspace_dir / "proj_perm"
    proj.mkdir()
    target = proj / "main.py"
    target.write_text("print('ok')", encoding="utf-8")

    service = PathSecurityService(unconfigured_settings)
    with patch("os.open", side_effect=PermissionError("Access denied")):
        with pytest.raises(AppException) as exc:
            service.safe_open_read_bytes(proj, "main.py", 1024)
        assert exc.value.code == "PERMISSION_DENIED"
        assert exc.value.status_code == 403


def test_api_rejects_outside_workspace_project_and_protected_file(
    client: TestClient, workspace_dir: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside_api"
    outside.mkdir()
    resp = client.post(
        "/api/v1/projects",
        json={"name": "bad-proj", "root_path": str(outside)},
    )
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "WORKSPACE_BOUNDARY_VIOLATION"

    valid = workspace_dir / "valid_api"
    valid.mkdir()
    proj = client.post(
        "/api/v1/projects",
        json={"name": "good-proj", "root_path": str(valid)},
    ).json()

    bad_file = client.post(
        f"/api/v1/projects/{proj['id']}/files",
        json={"relative_path": "../.env", "size_bytes": 10},
    )
    assert bad_file.status_code == 400

    env_file = client.post(
        f"/api/v1/projects/{proj['id']}/files",
        json={"relative_path": ".env", "size_bytes": 10},
    )
    assert env_file.status_code == 403


def test_env_example_workspace_configuration_is_valid_when_loaded(tmp_path: Path) -> None:
    env_example = Path(__file__).resolve().parents[1] / ".env.example"
    loaded = Settings(_env_file=str(env_example))
    assert len(loaded.allowed_workspace_roots) >= 1
    assert Path(loaded.allowed_workspace_roots[0]).is_absolute()

    service = PathSecurityService(loaded)
    service.ensure_default_workspace()
    roots = service.get_validated_workspace_roots()
    assert len(roots) >= 1
    assert all(r.is_absolute() for r in roots)

    bad_rel = Settings(
        database_url=f"sqlite:///{(tmp_path / 'rel.db').as_posix()}",
        allowed_workspace_roots=["./workspaces"],
    )
    with pytest.raises(AppException) as exc:
        PathSecurityService(bad_rel).get_validated_workspace_roots()
    assert exc.value.code == "INVALID_WORKSPACE_ROOT"
