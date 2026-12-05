"""Comprehensive Phase 6 tests: cross-file symbols, semantic arity, neighbor loading, and regression."""

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from tests.conftest import TEST_ADMIN_PASSWORD, login_test_client

from app.core.config import Settings
from app.core.exceptions import AppException
from app.main import create_app
from app.models.project_file import ProjectFile
from app.services.gemini_analysis_service import GeminiAnalysisService
from app.services.project_graph_service import ProjectGraphService
from app.services.static_analysis_service import StaticAnalysisService


def test_python_cross_file_imports_symbols_and_signatures(
    client: TestClient, workspace_dir: Path
) -> None:
    proj_dir = workspace_dir / "py_phase6"
    (proj_dir / "pkg").mkdir(parents=True)
    (proj_dir / "pkg" / "__init__.py").write_text(
        "from .math_ops import add_nums\n__all__ = ['add_nums', 'sub_mod']\n", encoding="utf-8"
    )
    (proj_dir / "pkg" / "sub_mod.py").write_text("VAL = 42\n", encoding="utf-8")
    (proj_dir / "pkg" / "math_ops.py").write_text(
        "def add_nums(a: int, b: int = 0) -> int:\n    return a + b\n"
        "def unused_helper() -> int:\n    return 99\n",
        encoding="utf-8",
    )
    (proj_dir / "pkg" / "dyn_mod.py").write_text(
        "def __getattr__(name: str) -> object:\n    return name\n", encoding="utf-8"
    )
    (proj_dir / "pkg" / "app.py").write_text(
        "from typing import TYPE_CHECKING\n"
        "from .math_ops import add_nums, missing_sym\n"
        "from pkg.math_ops import add_nums as add_alias\n"
        "from .dyn_mod import dynamic_ok\n"
        "if TYPE_CHECKING:\n"
        "    from .missing_types import TypeOnly\n"
        "try:\n"
        "    from .opt_missing import opt\n"
        "except ImportError:\n"
        "    opt = None\n\n"
        "def run() -> int:\n"
        "    x = add_nums(1, 2)\n"
        "    y = add_alias()\n"
        "    z = add_nums(1, 2, 3)\n"
        "    w = add_nums(1, nope=5)\n"
        "    _ = (missing_sym, dynamic_ok, opt)\n"
        "    return x + y + z + w\n",
        encoding="utf-8",
    )

    pid = client.post(
        "/api/v1/projects", json={"name": "py-phase6", "root_path": str(proj_dir)}
    ).json()["id"]
    client.post(f"/api/v1/projects/{pid}/scan-files")

    run = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()
    findings = client.get(f"/api/v1/analyses/{run['id']}/findings").json()

    rule_ids = [f["rule_id"] for f in findings]
    assert "GRAPH003" in rule_ids  # missing_sym
    assert rule_ids.count("PY013") == 3  # add_alias(), add_nums(1,2,3), add_nums(1, nope=5)
    assert "GRAPH004" in rule_ids  # unused_helper in math_ops.py
    # TYPE_CHECKING, try/except ImportError, and __getattr__ dynamic_ok must NOT be flagged
    titles_joined = " ".join(f["title"] for f in findings)
    assert "missing_types" not in titles_joined
    assert "opt_missing" not in titles_joined
    assert "dynamic_ok" not in titles_joined


def test_python_read_before_assignment_py014() -> None:
    svc = StaticAnalysisService()

    bad_src = """def calc(flag: bool) -> int:
    res = x + 1
    x = 5 if flag else 10
    return res
"""
    findings, err = svc.analyze_file("Python", bad_src)
    assert err is False
    assert any(f.rule_id == "PY014" and "'x'" in f.title for f in findings)

    # Conditional branch assignment BEFORE read is valid and must NOT trigger PY014
    ok_src = """def calc_ok(flag: bool) -> int:
    if flag:
        x = 5
    else:
        x = 10
    return x + 1
"""
    ok_findings, ok_err = svc.analyze_file("Python", ok_src)
    assert ok_err is False
    assert not any(f.rule_id == "PY014" for f in ok_findings)


def test_js_ts_cross_file_exports_tsconfig_and_sem001(
    client: TestClient, workspace_dir: Path
) -> None:
    proj_dir = workspace_dir / "ts_phase6"
    (proj_dir / "src" / "utils").mkdir(parents=True)
    (proj_dir / "tsconfig.json").write_text(
        '{"compilerOptions": {"baseUrl": ".", "paths": {"@utils/*": ["src/utils/*"]}}}',
        encoding="utf-8",
    )
    (proj_dir / "src" / "utils" / "ops.ts").write_text(
        "export interface Config { debug: boolean; }\n"
        "export function fixedAdd(a: number, b: number): number { return a + b; }\n"
        "export function flexLog(...args: unknown[]): void { console.log(args); }\n",
        encoding="utf-8",
    )
    (proj_dir / "src" / "utils" / "barrel.ts").write_text(
        "export * from './ops';\n", encoding="utf-8"
    )
    (proj_dir / "src" / "main.ts").write_text(
        "import type { Config } from '@utils/ops';\n"
        "import { fixedAdd, missingOp } from '@utils/ops';\n"
        "import { flexLog, anythingFromBarrel } from './utils/barrel';\n"
        "export function run(cfg: Config): number {\n"
        "  flexLog('ok');\n"
        "  return fixedAdd(1) + (missingOp ? 0 : 0) + (anythingFromBarrel ? 0 : 0) + (cfg.debug ? 1 : 0);\n"
        "}\n",
        encoding="utf-8",
    )

    pid = client.post(
        "/api/v1/projects", json={"name": "ts-phase6", "root_path": str(proj_dir)}
    ).json()["id"]
    client.post(f"/api/v1/projects/{pid}/scan-files")

    run = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()
    findings = client.get(f"/api/v1/analyses/{run['id']}/findings").json()

    rule_ids = {f["rule_id"] for f in findings}
    assert "GRAPH003" in rule_ids  # missingOp from @utils/ops
    assert "SEM001" in rule_ids  # fixedAdd(1) expects 2 args
    # barrel.ts uses export * -> anythingFromBarrel must NOT be flagged
    assert not any("anythingFromBarrel" in f["title"] for f in findings)
    # flexLog(...args) has rest parameter -> must NOT trigger SEM001
    assert not any("flexLog" in f["title"] for f in findings)


def test_selected_file_neighbor_loading_isolation_and_unreadable_neighbor(
    client: TestClient, workspace_dir: Path
) -> None:
    proj_dir = workspace_dir / "sel_neighbor_proj"
    proj_dir.mkdir()
    # Neighbor has its own static bug (PY004 mutable default), which MUST NOT appear in selected-file findings!
    (proj_dir / "helper.py").write_text(
        "def good_fn(a: int, b: int) -> int:\n    return a + b\n"
        "def helper_bug(x=[]):\n    return x\n",
        encoding="utf-8",
    )
    (proj_dir / "target.py").write_text(
        "from .helper import good_fn, nope_fn\n"
        "def run() -> int:\n    return good_fn(1) + (0 if nope_fn else 0)\n",
        encoding="utf-8",
    )

    pid = client.post(
        "/api/v1/projects", json={"name": "sel-neighbor", "root_path": str(proj_dir)}
    ).json()["id"]
    client.post(f"/api/v1/projects/{pid}/scan-files")
    files = {f["relative_path"]: f for f in client.get(f"/api/v1/projects/{pid}/files").json()}

    # Selected-file analysis on target.py loads helper.py safely for symbols, emits ONLY target.py findings
    sel = client.post(
        f"/api/v1/projects/{pid}/analyze",
        json={"use_gemini": False, "file_ids": [files["target.py"]["id"]]},
    ).json()
    assert sel["total_files_scanned"] == 1
    sel_findings = client.get(f"/api/v1/analyses/{sel['id']}/findings").json()
    assert all(f["relative_path"] == "target.py" for f in sel_findings)
    assert {f["rule_id"] for f in sel_findings} >= {"GRAPH003", "PY013"}
    assert not any(f["rule_id"] == "PY004" for f in sel_findings)

    # Unreadable neighbor -> partial status, no fabricated GRAPH003
    (proj_dir / "helper.py").write_bytes(b"\x00\x01\x02")
    part = client.post(
        f"/api/v1/projects/{pid}/analyze",
        json={"use_gemini": False, "file_ids": [files["target.py"]["id"]]},
    ).json()
    assert part["status"] == "partial"
    assert "helper.py" in (part["error_message"] or "")
    part_findings = client.get(f"/api/v1/analyses/{part['id']}/findings").json()
    assert not any(f["rule_id"] == "GRAPH003" for f in part_findings)


def test_phase6_preserves_gemini_fallback_and_phase4_repair_verify(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    proj_dir = ws / "repair_compat"
    proj_dir.mkdir()

    db_file = tmp_path / "p6.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        gemini_api_key="AIzaFakePhase6CompatKey1234567890",
        gemini_model="gemini-2.5-flash",
        cors_origins=["http://localhost:5173"],
        allowed_workspace_roots=[str(ws)],
        admin_password=TEST_ADMIN_PASSWORD,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        login_test_client(client)
        pid = client.post(
            "/api/v1/projects", json={"name": "p6-compat", "root_path": str(proj_dir)}
        ).json()["id"]
        created = client.post(
            f"/api/v1/projects/{pid}/files/create",
            json={"relative_path": "mod.py", "content": "def bad(x=[]):\n    return x\n"},
        ).json()

        with patch.object(
            GeminiAnalysisService, "_call_gemini_sync", side_effect=RuntimeError("503 down")
        ):
            run = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": True}).json()
        assert run["status"] == "partial"
        assert run["gemini_status"] == "failed"
        findings = client.get(f"/api/v1/analyses/{run['id']}/findings").json()
        assert any(f["rule_id"] == "PY004" for f in findings)
        assert created["id"] == findings[0]["project_file_id"]


def test_graph004_default_export_handling() -> None:
    graph_svc = ProjectGraphService()

    def make_pf(fid: int, path: str, lang: str = "JavaScript") -> ProjectFile:
        return ProjectFile(
            id=fid, project_id=1, relative_path=path, language=lang, size_bytes=120, status="active"
        )

    # 1. Default-exported named fn, anonymous default fn, named export, and re-exported default
    files = [
        make_pf(1, "src/named_def.js"),
        make_pf(2, "src/anon_def.js"),
        make_pf(3, "src/named_only.js"),
        make_pf(4, "src/reexport_src.js"),
        make_pf(5, "src/reexport_barrel.js"),
        make_pf(6, "src/mixed_unused_def.js"),
        make_pf(7, "src/mixed_unused_named.js"),
        make_pf(8, "src/main.js"),
    ]
    sources = {
        1: "export default function defExport() { return true; }\n",
        2: "export default function () { return 42; }\n",
        3: "export function namedUsed() { return 1; }\n",
        4: "export default function originDef() { return 'ok'; }\n",
        5: "export { default as reDef } from './reexport_src';\n",
        6: "export default function unusedDef() { return 0; }\nexport function usedSide() { return 1; }\n",
        7: "export default function usedDef() { return 1; }\nexport function unusedSide() { return 2; }\n",
        8: (
            "import defExport from './named_def';\n"
            "import anonDef from './anon_def';\n"
            "import { namedUsed } from './named_only';\n"
            "import { reDef } from './reexport_barrel';\n"
            "import { usedSide } from './mixed_unused_def';\n"
            "import usedDef from './mixed_unused_named';\n"
            "export function run() {\n"
            "  return [defExport(), anonDef(), namedUsed(), reDef(), usedSide(), usedDef()];\n"
            "}\n"
        ),
    }

    findings_by_id, _ = graph_svc.analyze_dependencies(files, sources, is_full_project=True)
    # No GRAPH004 on default-exported named fn, anon default fn, named export, or re-exported default
    for fid in (1, 2, 3, 4, 5):
        assert not [f for f in findings_by_id.get(fid, []) if f.rule_id == "GRAPH004"]

    # Unused default export alongside a used named export -> GRAPH004 on 'default'
    f6_g4 = [f for f in findings_by_id.get(6, []) if f.rule_id == "GRAPH004"]
    assert len(f6_g4) == 1
    assert "'default'" in f6_g4[0].title

    # Used default export alongside an unused named export -> GRAPH004 on 'unusedSide' only
    f7_g4 = [f for f in findings_by_id.get(7, []) if f.rule_id == "GRAPH004"]
    assert len(f7_g4) == 1
    assert "unusedSide" in f7_g4[0].title


def test_py014_lambda_and_nested_scope_pruning() -> None:
    svc = StaticAnalysisService()

    # Clean cases: lambda before/after assignment, nested def/async def/class method
    clean_src = (
        "def clean_cases() -> int:\n"
        "    before = 10\n"
        "    cb_before = lambda: before\n"
        "    cb_later = lambda: later\n"
        "    def inner_sync() -> int:\n"
        "        return later\n"
        "    async def inner_async() -> int:\n"
        "        return later\n"
        "    class InnerCls:\n"
        "        def method(self) -> int:\n"
        "            return later\n"
        "    later = 42\n"
        "    _ = (inner_sync, inner_async, InnerCls)\n"
        "    return cb_before() + cb_later()\n"
    )
    clean_findings, parse_failed = svc.analyze_file("Python", clean_src)
    assert parse_failed is False
    assert not any(f.rule_id == "PY014" for f in clean_findings)

    # Bug cases: immediate read before assign, lambda default arg evaluated immediately, read after lambda
    bug_src = (
        "def bug_cases() -> int:\n"
        "    x = imm + 1\n"
        "    imm = 2\n"
        "    cb_def = lambda d=def_later: d\n"
        "    def_later = 3\n"
        "    cb_ok = lambda: after_var\n"
        "    y = after_var + 1\n"
        "    after_var = 4\n"
        "    return x + y + cb_def() + cb_ok()\n"
    )
    bug_findings, parse_failed2 = svc.analyze_file("Python", bug_src)
    assert parse_failed2 is False
    py014_titles = [f.title for f in bug_findings if f.rule_id == "PY014"]
    assert any("'imm'" in t for t in py014_titles)
    assert any("'def_later'" in t for t in py014_titles)
    assert any("'after_var'" in t for t in py014_titles)
    assert len(py014_titles) == 3
