"""Phase 11.1–11.7 & 11.10: Semantic regression tests and repair workflow compatibility."""

import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from tests.conftest import TEST_ADMIN_PASSWORD, login_test_client

from app.core.config import Settings
from app.main import create_app
from app.models.project_file import ProjectFile
from app.services.gemini_repair_service import GeminiRepairService
from app.services.project_graph_service import ProjectGraphService
from app.services.static_analysis_service import StaticAnalysisService


def test_phase11_python_self_assign_while_guard_and_boolop_coro() -> None:
    svc = StaticAnalysisService()

    # Positive: PY016 self-assignment + PY015 inside BoolOp
    pos = (
        "async def ready() -> bool:\n"
        "    return True\n\n"
        "async def run(flag: bool, x: int) -> int:\n"
        "    x = x\n"
        "    if flag and ready():\n"
        "        return x\n"
        "    while not ready() or flag:\n"
        "        break\n"
        "    return 0\n"
    )
    findings, parse_failed = svc.analyze_file("Python", pos)
    assert parse_failed is False
    rules = [f.rule_id for f in findings]
    assert rules.count("PY016") == 1
    assert rules.count("PY015") == 2

    # Negative: self.x = x, x = y, while loop preserving correlated guard, awaited BoolOp
    neg = (
        "class Box:\n"
        "    def __init__(self, x: int) -> None:\n"
        "        self.x = x\n\n"
        "async def ready() -> bool:\n"
        "    return True\n\n"
        "async def clean(flag: bool, n: int) -> int:\n"
        "    if flag:\n"
        "        val = 1\n"
        "    i = 0\n"
        "    while i < n:\n"
        "        if flag:\n"
        "            i += val\n"
        "        i += 1\n"
        "    if flag and await ready():\n"
        "        return i\n"
        "    return 0\n"
    )
    clean_findings, _ = svc.analyze_file("Python", neg)
    assert clean_findings == []


def test_phase11_ts_interface_type_import_and_default_export_arity() -> None:
    svc = StaticAnalysisService()

    # TS104 negative: interface method signature with same name as type-only import
    ts_clean = (
        "import type { Role } from './types';\n"
        "export interface RoleApi {\n"
        "  Role(id: string): Role;\n"
        "}\n"
    )
    findings, _ = svc.analyze_file("TypeScript", ts_clean)
    assert [f for f in findings if f.rule_id == "TS104"] == []

    # Cross-file default export function arity (SEM001 positive & negative)
    graph = ProjectGraphService()
    pf1 = ProjectFile(id=1, project_id=1, relative_path="src/calc.ts", language="TypeScript", size_bytes=80, status="active")
    pf2 = ProjectFile(id=2, project_id=1, relative_path="src/app.ts", language="TypeScript", size_bytes=80, status="active")

    bad_srcs = {
        1: "export default function compute(a: number, b: number): number { return a + b; }\n",
        2: "import compute from './calc';\nexport const x = compute(1);\n",
    }
    bad_g, _ = graph.analyze_dependencies([pf1, pf2], bad_srcs, is_full_project=True)
    assert [f.rule_id for f in bad_g.get(2, [])] == ["SEM001"]

    good_srcs = {
        1: "function compute(a: number, b: number): number { return a + b; }\nexport default compute;\n",
        2: "import compute from './calc';\nexport interface Calc { compute(x: number): number; }\nexport const x = compute(1, 2);\n",
    }
    good_g, _ = graph.analyze_dependencies([pf1, pf2], good_srcs, is_full_project=True)
    assert good_g.get(2, []) == []


def test_phase11_repair_compatibility_with_py016_finding(tmp_path: Path) -> None:
    ws = tmp_path.resolve() / "ws"
    proj_dir = ws / "p11_repair"
    proj_dir.mkdir(parents=True)

    db_file = tmp_path.resolve() / "p11_repair.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        gemini_api_key="AIzaFakePhase11RepairKey1234567890",
        gemini_model="gemini-2.5-flash",
        allowed_workspace_roots=[str(ws)],
        admin_password=TEST_ADMIN_PASSWORD,
    )
    app = create_app(settings)
    orig_src = "def f(x: int) -> int:\n    x = x\n    return x\n"
    fixed_src = "def f(x: int) -> int:\n    return x\n"
    with TestClient(app) as client:
        login_test_client(client)
        pid = client.post(
            "/api/v1/projects", json={"name": "p11-repair", "root_path": str(proj_dir)}
        ).json()["id"]
        created = client.post(
            f"/api/v1/projects/{pid}/files/create",
            json={"relative_path": "mod.py", "content": orig_src},
        ).json()

        run = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()
        findings = client.get(f"/api/v1/analyses/{run['id']}/findings").json()
        fid = next(f["id"] for f in findings if f["rule_id"] == "PY016")

        repair_payload = json.dumps(
            {
                "summary": "Remove redundant self-assignment",
                "explanation": "x = x has no effect.",
                "expected_impact": "Cleans redundant statement.",
                "potential_risks": "None.",
                "verification_recommendations": "Re-run static analysis.",
                "proposed_content": fixed_src,
            }
        )
        with patch.object(GeminiRepairService, "_call_gemini_sync", return_value=repair_payload):
            rep = client.post(
                "/api/v1/repairs/generate",
                json={
                    "project_id": pid,
                    "file_id": created["id"],
                    "analysis_id": run["id"],
                    "finding_id": fid,
                    "expected_sha256": created["sha256_hash"],
                },
            )
        assert rep.status_code == 201
        rid = rep.json()["id"]
        assert rep.json()["approval_status"] == "awaiting_approval"
        assert (proj_dir / "mod.py").read_text(encoding="utf-8") == orig_src

        assert client.get(f"/api/v1/repairs/{rid}/preview").status_code == 200
        assert client.post(f"/api/v1/repairs/{rid}/approve", json={"notes": "ok"}).status_code == 200
        applied = client.post(
            f"/api/v1/repairs/{rid}/apply",
            json={"expected_original_sha256": created["sha256_hash"]},
        )
        assert applied.status_code == 200
        assert (proj_dir / "mod.py").read_text(encoding="utf-8") == fixed_src

        verified = client.post(f"/api/v1/repairs/{rid}/verify")
        assert verified.status_code == 200
        assert verified.json()["verification_status"] == "passed"

        rolled = client.post(
            f"/api/v1/repairs/{rid}/rollback",
            json={"expected_current_sha256": applied.json()["proposed_sha256"]},
        )
        assert rolled.status_code == 200
        assert (proj_dir / "mod.py").read_text(encoding="utf-8") == orig_src
