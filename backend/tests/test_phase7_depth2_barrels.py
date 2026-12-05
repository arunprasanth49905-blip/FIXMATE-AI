"""Phase 7.1.2 tests: safe depth-2 dependency loading, barrel resolution, and isolation."""

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from tests.conftest import TEST_ADMIN_PASSWORD, login_test_client

from app.core.config import Settings
from app.main import create_app
from app.services.path_security import PathSecurityService
from app.services.symbol_index_service import SymbolIndexService


def test_python_depth2_package_barrel_and_depth3_cutoff(
    client: TestClient, workspace_dir: Path
) -> None:
    proj_dir = workspace_dir / "p712_py_barrel"
    (proj_dir / "pkg").mkdir(parents=True)

    # Depth 3: should NEVER be loaded in selected-file mode on selected.py
    (proj_dir / "pkg" / "deep3.py").write_text(
        "def deep_fn(x: int) -> int:\n    return x\n", encoding="utf-8"
    )
    # Depth 2: loaded through pkg/__init__.py; has a PY004 bug that must NOT leak into selected.py findings
    (proj_dir / "pkg" / "original_module.py").write_text(
        "from .deep3 import deep_fn\n"
        "def compute(a: int, b: int) -> int:\n    return a + b\n"
        "def neighbor_bug(x=[]):\n    return x\n",
        encoding="utf-8",
    )
    # Depth 1: package barrel
    (proj_dir / "pkg" / "__init__.py").write_text(
        "from .original_module import compute as calc, deep_fn\n", encoding="utf-8"
    )
    # Direct depth-1 helper
    (proj_dir / "direct.py").write_text("def ok(x: int) -> int:\n    return x\n", encoding="utf-8")
    # Unrelated file: must NEVER be loaded
    (proj_dir / "unrelated.py").write_text("def nope():\n    return 0\n", encoding="utf-8")
    # Selected target
    (proj_dir / "selected.py").write_text(
        "from pkg import calc, deep_fn, missing_export\n"
        "from direct import ok\n"
        "def run() -> int:\n"
        "    return ok(1) + calc(1) + (deep_fn(1) if deep_fn else 0) + (0 if missing_export else 0)\n",
        encoding="utf-8",
    )

    pid = client.post(
        "/api/v1/projects", json={"name": "p712-py", "root_path": str(proj_dir)}
    ).json()["id"]
    client.post(f"/api/v1/projects/{pid}/scan-files")
    files = {f["relative_path"]: f["id"] for f in client.get(f"/api/v1/projects/{pid}/files").json()}

    orig_build = SymbolIndexService.build_module_index
    orig_read = PathSecurityService.safe_open_read_bytes
    indexed: list[str] = []
    read_paths: list[str] = []

    def track_build(self: SymbolIndexService, pf, src: str):
        indexed.append(pf.relative_path)
        return orig_build(self, pf, src)

    def track_read(self: PathSecurityService, root: Path, rel: str, max_bytes: int):
        read_paths.append(rel)
        return orig_read(self, root, rel, max_bytes)

    with (
        patch.object(SymbolIndexService, "build_module_index", track_build),
        patch.object(PathSecurityService, "safe_open_read_bytes", track_read),
    ):
        res = client.post(
            f"/api/v1/projects/{pid}/analyze",
            json={"use_gemini": False, "file_ids": [files["selected.py"]]},
        )

    assert res.status_code == 201
    run = res.json()
    assert run["status"] == "completed"
    assert run["total_files_scanned"] == 1

    # Depth 0 (selected.py), Depth 1 (pkg/__init__.py, direct.py), Depth 2 (pkg/original_module.py)
    expected_loaded = {"selected.py", "pkg/__init__.py", "direct.py", "pkg/original_module.py"}
    assert set(indexed) == expected_loaded
    assert len(indexed) == len(expected_loaded)  # no duplicate indexing
    assert "pkg/deep3.py" not in read_paths
    assert "unrelated.py" not in read_paths

    findings = client.get(f"/api/v1/analyses/{run['id']}/findings").json()
    assert all(f["relative_path"] == "selected.py" for f in findings)
    rule_ids = {f["rule_id"] for f in findings}
    assert "PY013" in rule_ids  # calc(1) resolved through pkg/__init__.py -> pkg/original_module.py
    assert "GRAPH003" in rule_ids  # missing_export in pkg/__init__.py
    assert "PY004" not in rule_ids  # neighbor bug never leaks


def test_ts_depth2_index_barrel_alias_reexports_and_star_export(
    client: TestClient, workspace_dir: Path
) -> None:
    proj_dir = workspace_dir / "p712_ts_barrel"
    (proj_dir / "src" / "utils").mkdir(parents=True)
    (proj_dir / "tsconfig.json").write_text(
        '{"compilerOptions": {"baseUrl": ".", "paths": {"@utils": ["src/utils"], "@utils/*": ["src/utils/*"]}}}',
        encoding="utf-8",
    )
    (proj_dir / "src" / "utils" / "implementation.ts").write_text(
        "export function fixedPair(a: number, b: number): number { return a + b; }\n"
        "export function starHelper(x: number): number { return x * 2; }\n",
        encoding="utf-8",
    )
    (proj_dir / "src" / "utils" / "index.ts").write_text(
        "export { fixedPair as pairAlias } from './implementation';\n",
        encoding="utf-8",
    )
    (proj_dir / "src" / "utils" / "star_barrel.ts").write_text(
        "export * from './implementation';\n",
        encoding="utf-8",
    )
    (proj_dir / "src" / "selected.ts").write_text(
        "import { pairAlias } from '@utils';\n"
        "import { starHelper } from './utils/star_barrel';\n"
        "import { missingFn } from './missing_local';\n"
        "export function run(): number {\n"
        "  return pairAlias(1) + starHelper(2) + (missingFn ? 0 : 0);\n"
        "}\n",
        encoding="utf-8",
    )

    pid = client.post(
        "/api/v1/projects", json={"name": "p712-ts", "root_path": str(proj_dir)}
    ).json()["id"]
    client.post(f"/api/v1/projects/{pid}/scan-files")
    files = {f["relative_path"]: f["id"] for f in client.get(f"/api/v1/projects/{pid}/files").json()}

    run = client.post(
        f"/api/v1/projects/{pid}/analyze",
        json={"use_gemini": False, "file_ids": [files["src/selected.ts"]]},
    ).json()
    assert run["status"] == "completed"
    findings = client.get(f"/api/v1/analyses/{run['id']}/findings").json()
    assert all(f["relative_path"] == "src/selected.ts" for f in findings)
    rule_ids = {f["rule_id"] for f in findings}
    assert "SEM001" in rule_ids  # pairAlias(1) resolved via @utils -> index.ts -> implementation.ts
    assert "GRAPH001" in rule_ids  # ./missing_local is nonfatal
    assert "GRAPH003" not in rule_ids  # starHelper from export * is not falsely flagged


def test_depth2_cycles_diamond_paths_and_unreadable_depth2_neighbor(
    client: TestClient, workspace_dir: Path
) -> None:
    proj_dir = workspace_dir / "p712_diamond"
    proj_dir.mkdir()
    # Diamond + cycle: selected -> b, c; b -> shared, selected; c -> shared
    (proj_dir / "shared.py").write_text("def shared_fn(x: int, y: int) -> int:\n    return x + y\n", encoding="utf-8")
    (proj_dir / "b.py").write_text("from shared import shared_fn\nfrom selected import entry\n", encoding="utf-8")
    (proj_dir / "c.py").write_text("from shared import shared_fn\n", encoding="utf-8")
    (proj_dir / "selected.py").write_text("import b\nimport c\ndef entry():\n    return (b, c)\n", encoding="utf-8")

    pid = client.post(
        "/api/v1/projects", json={"name": "p712-diamond", "root_path": str(proj_dir)}
    ).json()["id"]
    client.post(f"/api/v1/projects/{pid}/scan-files")
    files = {f["relative_path"]: f["id"] for f in client.get(f"/api/v1/projects/{pid}/files").json()}

    orig_build = SymbolIndexService.build_module_index
    indexed: list[str] = []

    def track_build(self: SymbolIndexService, pf, src: str):
        indexed.append(pf.relative_path)
        return orig_build(self, pf, src)

    with patch.object(SymbolIndexService, "build_module_index", track_build):
        run = client.post(
            f"/api/v1/projects/{pid}/analyze",
            json={"use_gemini": False, "file_ids": [files["selected.py"]]},
        ).json()
    assert run["status"] == "completed"
    # shared.py reached via both b.py and c.py is indexed only once; cycle back to selected.py terminates
    assert sorted(indexed) == ["b.py", "c.py", "selected.py", "shared.py"]

    # Unreadable depth-2 neighbor -> partial status
    (proj_dir / "shared.py").write_bytes(b"\x00\x01\x02")
    part_run = client.post(
        f"/api/v1/projects/{pid}/analyze",
        json={"use_gemini": False, "file_ids": [files["selected.py"]]},
    ).json()
    assert part_run["status"] == "partial"
    assert "shared.py" in (part_run["error_message"] or "")


def test_depth2_oversized_neighbor_partial_status(tmp_path: Path) -> None:
    ws = tmp_path.resolve() / "ws"
    proj_dir = ws / "oversized_d2"
    proj_dir.mkdir(parents=True)
    (proj_dir / "d2.py").write_text("x = 1\n", encoding="utf-8")
    (proj_dir / "d1.py").write_text("from d2 import x\n", encoding="utf-8")
    (proj_dir / "sel.py").write_text("from d1 import x\ny = x\n", encoding="utf-8")

    db_file = tmp_path.resolve() / "d2_limit.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        allowed_workspace_roots=[str(ws)],
        admin_password=TEST_ADMIN_PASSWORD,
        max_analysis_total_bytes=4096,
        max_file_size_bytes=1024,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        login_test_client(client)
        pid = client.post(
            "/api/v1/projects", json={"name": "d2-limit", "root_path": str(proj_dir)}
        ).json()["id"]
        client.post(f"/api/v1/projects/{pid}/scan-files")
        files = {f["relative_path"]: f["id"] for f in client.get(f"/api/v1/projects/{pid}/files").json()}
        # Grow indexed depth-2 neighbor past max_file_size_bytes (1024) before analysis
        (proj_dir / "d2.py").write_text("x = 1\n" * 600, encoding="utf-8")
        run = client.post(
            f"/api/v1/projects/{pid}/analyze",
            json={"use_gemini": False, "file_ids": [files["sel.py"]]},
        ).json()
        assert run["status"] == "partial"
        assert "d2.py" in (run["error_message"] or "")
