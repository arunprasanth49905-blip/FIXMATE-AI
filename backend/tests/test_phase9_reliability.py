"""Phase 9 regression tests: PY005 LHS None, PY015 condition, JS004 LHS null, JS009/010, and repair compat."""

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from tests.conftest import TEST_ADMIN_PASSWORD, login_test_client

from app.core.config import Settings
from app.main import create_app
from app.services.gemini_repair_service import GeminiRepairService
from app.services.static_analysis_service import StaticAnalysisService


def test_python_phase9_none_lhs_and_coroutine_in_condition() -> None:
    svc = StaticAnalysisService()

    src = (
        "async def check() -> bool:\n"
        "    return True\n\n"
        "async def run(val: object) -> int:\n"
        "    if None == val:\n"
        "        return 0\n"
        "    if check():\n"
        "        return 1\n"
        "    return await check()\n"
    )
    findings, parse_failed = svc.analyze_file("Python", src)
    assert parse_failed is False
    rules = [f.rule_id for f in findings]
    assert "PY005" in rules
    assert "PY015" in rules
    assert len([r for r in rules if r == "PY015"]) == 1  # await check() is clean


def test_py005_ordinary_and_chained_none_comparisons() -> None:
    svc = StaticAnalysisService()

    cases: list[tuple[str, int]] = [
        ("def f(value):\n    return value == None\n", 1),
        ("def f(value):\n    return None == value\n", 1),
        ("def f(value):\n    return value != None\n", 1),
        ("def f(value):\n    return None != value\n", 1),
        ("def f(value, other):\n    return None == value == other\n", 1),
        ("def f(value, other):\n    return value == None == other\n", 1),
        ("def f(value, other):\n    return value == other == None\n", 1),
        ("def f(value):\n    return None == value == None\n", 2),
        ("def f(value, other):\n    return value == other\n", 0),
        ("def f(value):\n    return value is None\n", 0),
        ("def f(value):\n    return value is not None\n", 0),
    ]
    for src, expected_count in cases:
        findings, parse_failed = svc.analyze_file("Python", src)
        assert parse_failed is False
        py005 = [f for f in findings if f.rule_id == "PY005"]
        assert len(py005) == expected_count, f"Unexpected PY005 count for {src!r}: {py005}"


def test_js_ts_phase9_null_yoda_destruct_const_increment_and_same_line_unreachable() -> None:
    svc = StaticAnalysisService()

    for lang, prefix in (("JavaScript", "JS"), ("TypeScript", "TS")):
        bug_src = (
            "function f(obj) {\n"
            "  const { count, alias: renamed } = obj;\n"
            "  count = 2;\n"
            "  renamed++;\n"
            "  return count; const dead = 1;\n"
            "}\n"
        )
        findings, parse_failed = svc.analyze_file(lang, bug_src)
        assert parse_failed is False
        rules = [f.rule_id for f in findings]
        assert rules.count(f"{prefix}010") == 2
        assert f"{prefix}009" in rules

        clean_src = (
            "export const isNil = (v) => null == v || undefined != v;\n"
            "export function ok(obj) {\n"
            "  const { a } = obj;\n"
            "  let b = a;\n"
            "  b++;\n"
            "  return b;\n"
            "}\n"
        )
        clean_findings, _ = svc.analyze_file(lang, clean_src)
        assert clean_findings == []


def test_phase9_finding_compatible_with_phase4_repair_approval_workflow(tmp_path: Path) -> None:
    ws = tmp_path.resolve() / "ws"
    proj_dir = ws / "p9_repair"
    proj_dir.mkdir(parents=True)

    db_file = tmp_path.resolve() / "p9_repair.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        gemini_api_key="AIzaFakePhase9RepairKey1234567890",
        gemini_model="gemini-2.5-flash",
        allowed_workspace_roots=[str(ws)],
        admin_password=TEST_ADMIN_PASSWORD,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        login_test_client(client)
        pid = client.post(
            "/api/v1/projects", json={"name": "p9-repair", "root_path": str(proj_dir)}
        ).json()["id"]
        created = client.post(
            f"/api/v1/projects/{pid}/files/create",
            json={"relative_path": "app.py", "content": "def f(x):\n    return None == x\n"},
        ).json()

        run = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()
        findings = client.get(f"/api/v1/analyses/{run['id']}/findings").json()
        assert any(f["rule_id"] == "PY005" for f in findings)
        fid = next(f["id"] for f in findings if f["rule_id"] == "PY005")

        repair_json = (
            '{"summary": "Use identity check", '
            '"explanation": "Replace == None with is None.", '
            '"expected_impact": "Idiomatic None check.", '
            '"potential_risks": "None.", '
            '"verification_recommendations": "Re-run static analysis.", '
            '"proposed_content": "def f(x):\\n    return x is None\\n"}'
        )
        with patch.object(GeminiRepairService, "_call_gemini_sync", return_value=repair_json):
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
        assert rep.json()["approval_status"] == "awaiting_approval"
        # File on disk must remain untouched until explicit approval & apply
        assert (proj_dir / "app.py").read_text(encoding="utf-8") == "def f(x):\n    return None == x\n"
