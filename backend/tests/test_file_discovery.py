"""Phase 3.1 tests for FileDiscoveryService and /api/v1/projects/{id}/scan-files."""

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


def test_file_discovery_sync_lifecycle(client: TestClient, workspace_dir: Path) -> None:
    proj_dir = workspace_dir / "scan_target"
    (proj_dir / "src" / "utils").mkdir(parents=True)
    (proj_dir / "node_modules" / "pkg").mkdir(parents=True)
    (proj_dir / ".git").mkdir(parents=True)

    # Supported files
    (proj_dir / "src" / "app.py").write_text("print('hello')\n", encoding="utf-8")
    (proj_dir / "src" / "utils" / "helper.js").write_text("export const x = 1;\n", encoding="utf-8")
    (proj_dir / "src" / "index.tsx").write_text("export const App = () => null;\n", encoding="utf-8")

    # Excluded / unsupported / binary / oversized
    (proj_dir / "node_modules" / "pkg" / "lib.js").write_text("var a = 1;\n", encoding="utf-8")
    (proj_dir / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    (proj_dir / ".env").write_text("GEMINI_API_KEY=secret\n", encoding="utf-8")
    (proj_dir / "README.md").write_text("# Docs\n", encoding="utf-8")
    (proj_dir / "src" / "bin.py").write_bytes(b"print('a')\x00\x01\x02")
    (proj_dir / "src" / "huge.py").write_text("x = 1\n" * 120000, encoding="utf-8")

    proj = client.post(
        "/api/v1/projects",
        json={"name": "scan-proj", "root_path": str(proj_dir)},
    ).json()
    pid = proj["id"]

    # First scan
    scan1 = client.post(f"/api/v1/projects/{pid}/scan-files")
    assert scan1.status_code == 200
    d1 = scan1.json()
    assert d1["indexed_files"] == 3
    assert d1["newly_added"] == 3
    assert d1["updated_files"] == 0
    assert d1["excluded_files"] >= 4
    assert d1["failed_files"] >= 2  # binary + huge
    assert set(d1["supported_languages"]) == {"JavaScript", "Python", "TypeScript"}

    # Second scan with 1 modified, 1 removed, 1 unchanged
    (proj_dir / "src" / "app.py").write_text("print('updated')\n", encoding="utf-8")
    (proj_dir / "src" / "utils" / "helper.js").unlink()

    scan2 = client.post(f"/api/v1/projects/{pid}/scan-files")
    assert scan2.status_code == 200
    d2 = scan2.json()
    assert d2["indexed_files"] == 2
    assert d2["updated_files"] == 1
    assert d2["unchanged_files"] == 1
    assert d2["removed_files"] == 1

    # Verify list_project_files preserves metadata and tracks removed status
    files = client.get(f"/api/v1/projects/{pid}/files").json()
    by_path = {f["relative_path"]: f for f in files}
    assert by_path["src/app.py"]["status"] == "active"
    assert by_path["src/utils/helper.js"]["status"] == "removed"


def test_file_discovery_handles_permission_error_on_subdir(
    client: TestClient, workspace_dir: Path
) -> None:
    proj_dir = workspace_dir / "perm_scan"
    (proj_dir / "locked").mkdir(parents=True)
    (proj_dir / "ok.py").write_text("x = 1\n", encoding="utf-8")

    proj = client.post(
        "/api/v1/projects",
        json={"name": "perm-proj", "root_path": str(proj_dir)},
    ).json()

    orig_scandir = __import__("os").scandir

    def fake_scandir(path):
        if str(path).endswith("locked"):
            raise PermissionError("Denied")
        return orig_scandir(path)

    with patch("app.services.file_discovery_service.os.scandir", side_effect=fake_scandir):
        resp = client.post(f"/api/v1/projects/{proj['id']}/scan-files")

    assert resp.status_code == 200
    data = resp.json()
    assert data["indexed_files"] == 1
    assert data["failed_files"] >= 1
    assert data["status"] == "partial"


def test_file_discovery_handles_stat_race_oserror(
    client: TestClient, workspace_dir: Path
) -> None:
    proj_dir = workspace_dir / "race_scan"
    proj_dir.mkdir()
    (proj_dir / "a_good.py").write_text("x = 1\n", encoding="utf-8")
    (proj_dir / "b_vanishing.py").write_text("y = 2\n", encoding="utf-8")

    proj = client.post(
        "/api/v1/projects",
        json={"name": "race-proj", "root_path": str(proj_dir)},
    ).json()

    orig_scandir = __import__("os").scandir

    class _VanishingEntry:
        def __init__(self, wrapped):
            self._wrapped = wrapped
            self.name = wrapped.name
            self.path = wrapped.path

        def is_dir(self, follow_symlinks=False):
            return self._wrapped.is_dir(follow_symlinks=follow_symlinks)

        def is_file(self, follow_symlinks=False):
            return self._wrapped.is_file(follow_symlinks=follow_symlinks)

        def stat(self, follow_symlinks=False):
            if self.name == "b_vanishing.py":
                raise OSError("File vanished during metadata lookup")
            return self._wrapped.stat(follow_symlinks=follow_symlinks)

    class _WrappedScandir:
        def __init__(self, path):
            self._cm = orig_scandir(path)

        def __enter__(self):
            return [_VanishingEntry(e) for e in self._cm.__enter__()]

        def __exit__(self, *args):
            return self._cm.__exit__(*args)

    with patch("app.services.file_discovery_service.os.scandir", side_effect=_WrappedScandir):
        resp = client.post(f"/api/v1/projects/{proj['id']}/scan-files")

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "partial"
    assert data["indexed_files"] == 1
    assert data["failed_files"] == 1
    assert any("b_vanishing.py" in w for w in data["warnings"])

    files = client.get(f"/api/v1/projects/{proj['id']}/files").json()
    assert len(files) == 1
    assert files[0]["relative_path"] == "a_good.py"
