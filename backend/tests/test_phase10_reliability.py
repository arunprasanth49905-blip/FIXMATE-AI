"""Phase 10.2, 10.3, 10.4 & 10.7: FP/FN regression tests, project reliability, and repair workflow compatibility."""

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from tests.conftest import TEST_ADMIN_PASSWORD, login_test_client

from app.core.config import Settings
from app.main import create_app
from app.services.gemini_repair_service import GeminiRepairService
from app.services.static_analysis_service import StaticAnalysisService


def test_phase10_py015_not_condition_positive_and_negative() -> None:
    svc = StaticAnalysisService()

    pos = (
        "async def ready() -> bool:\n"
        "    return True\n\n"
        "async def poll() -> int:\n"
        "    if not ready():\n"
        "        return 0\n"
        "    while not ready():\n"
        "        break\n"
        "    return 1\n"
    )
    findings, parse_failed = svc.analyze_file("Python", pos)
    assert parse_failed is False
    py015 = [f for f in findings if f.rule_id == "PY015"]
    assert len(py015) == 2

    neg = (
        "async def ready() -> bool:\n"
        "    return True\n\n"
        "async def poll() -> int:\n"
        "    if not await ready():\n"
        "        return 0\n"
        "    return 1\n"
    )
    clean, _ = svc.analyze_file("Python", neg)
    assert [f for f in clean if f.rule_id == "PY015"] == []


def test_phase10_js_ts_if_const_shadow_and_duplicate_destruct_decl() -> None:
    svc = StaticAnalysisService()

    for lang, prefix in (("JavaScript", "JS"), ("TypeScript", "TS")):
        pos = (
            "export function run(obj) {\n"
            "  const active = true;\n"
            "  if (active) {\n"
            "    active = false;\n"
            "  }\n"
            "  const id = 1;\n"
            "  const { id } = obj;\n"
            "  return id;\n"
            "}\n"
        )
        findings, parse_failed = svc.analyze_file(lang, pos)
        assert parse_failed is False
        rules = [f.rule_id for f in findings]
        assert rules.count(f"{prefix}010") == 1
        assert rules.count(f"{prefix}011") == 1

        neg = (
            "export function run(obj) {\n"
            "  const active = true;\n"
            "  function inner(active) {\n"
            "    active = false;\n"
            "    return active;\n"
            "  }\n"
            "  const { id } = obj;\n"
            "  if (id) {\n"
            "    const { id: innerId } = obj;\n"
            "    return innerId;\n"
            "  }\n"
            "  return inner(active);\n"
            "}\n"
        )
        clean, _ = svc.analyze_file(lang, neg)
        assert clean == []


def test_phase10_project_reliability_partial_parse_limits_and_repeat_stability(tmp_path: Path) -> None:
    ws = tmp_path.resolve() / "ws"
    p1_dir = ws / "proj_a"
    p2_dir = ws / "proj_b"
    p1_dir.mkdir(parents=True)
    p2_dir.mkdir(parents=True)

    db_file = tmp_path.resolve() / "p10_rel.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        gemini_api_key="",
        allowed_workspace_roots=[str(ws)],
        admin_password=TEST_ADMIN_PASSWORD,
        max_file_size_bytes=524288,
        max_analysis_total_bytes=4194304,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        login_test_client(client)
        # 1. Empty project fails cleanly (never reported as clean success)
        pid_empty = client.post(
            "/api/v1/projects", json={"name": "empty", "root_path": str(p2_dir)}
        ).json()["id"]
        empty_resp = client.post(f"/api/v1/projects/{pid_empty}/analyze", json={"use_gemini": False})
        assert empty_resp.status_code == 400

        # 2. Partially parseable project records syntax error + valid file findings consistently
        pid = client.post(
            "/api/v1/projects", json={"name": "mixed", "root_path": str(p1_dir)}
        ).json()["id"]
        client.post(
            f"/api/v1/projects/{pid}/files/create",
            json={"relative_path": "broken.py", "content": "def bad(:\n    pass\n"},
        )
        client.post(
            f"/api/v1/projects/{pid}/files/create",
            json={"relative_path": "ok.py", "content": "def f(x):\n    return None == x\n"},
        )
        r1 = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()
        r2 = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()
        assert r1["status"] == "completed"
        f1 = client.get(f"/api/v1/analyses/{r1['id']}/findings").json()
        f2 = client.get(f"/api/v1/analyses/{r2['id']}/findings").json()
        assert [(x["rule_id"], x["line_start"], x["title"]) for x in f1] == [
            (x["rule_id"], x["line_start"], x["title"]) for x in f2
        ]
        assert {"PY001", "PY005"} <= {x["rule_id"] for x in f1}


def test_phase10_full_repair_lifecycle_compatibility(tmp_path: Path) -> None:
    ws = tmp_path.resolve() / "ws"
    proj_dir = ws / "p10_repair"
    proj_dir.mkdir(parents=True)

    db_file = tmp_path.resolve() / "p10_repair.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        gemini_api_key="AIzaFakePhase10RepairKey1234567890",
        gemini_model="gemini-2.5-flash",
        allowed_workspace_roots=[str(ws)],
        admin_password=TEST_ADMIN_PASSWORD,
    )
    app = create_app(settings)
    orig_src = "async def ready() -> bool:\n    return True\nasync def run() -> int:\n    if not ready():\n        return 0\n    return 1\n"
    fixed_src = "async def ready() -> bool:\n    return True\nasync def run() -> int:\n    if not await ready():\n        return 0\n    return 1\n"
    with TestClient(app) as client:
        login_test_client(client)
        pid = client.post(
            "/api/v1/projects", json={"name": "p10-repair", "root_path": str(proj_dir)}
        ).json()["id"]
        created = client.post(
            f"/api/v1/projects/{pid}/files/create",
            json={"relative_path": "async_mod.py", "content": orig_src},
        ).json()

        run = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()
        findings = client.get(f"/api/v1/analyses/{run['id']}/findings").json()
        fid = next(f["id"] for f in findings if f["rule_id"] == "PY015")

        repair_json = (
            '{"summary": "Await coroutine in condition", '
            '"explanation": "Await ready() before negating.", '
            '"expected_impact": "Fixes unawaited coroutine check.", '
            '"potential_risks": "None.", '
            '"verification_recommendations": "Re-run static analysis.", '
            '"proposed_content": ' + repr(fixed_src).replace("'", '"') + "}"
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
        rid = rep.json()["id"]
        assert rep.json()["approval_status"] == "awaiting_approval"
        assert (proj_dir / "async_mod.py").read_text(encoding="utf-8") == orig_src

        assert client.get(f"/api/v1/repairs/{rid}/preview").status_code == 200
        assert client.post(f"/api/v1/repairs/{rid}/approve", json={"notes": "ok"}).status_code == 200
        applied = client.post(
            f"/api/v1/repairs/{rid}/apply",
            json={"expected_original_sha256": created["sha256_hash"]},
        )
        assert applied.status_code == 200
        assert (proj_dir / "async_mod.py").read_text(encoding="utf-8") == fixed_src

        verified = client.post(f"/api/v1/repairs/{rid}/verify")
        assert verified.status_code == 200
        assert verified.json()["verification_status"] == "passed"

        rolled = client.post(
            f"/api/v1/repairs/{rid}/rollback",
            json={"expected_current_sha256": applied.json()["proposed_sha256"]},
        )
        assert rolled.status_code == 200
        assert (proj_dir / "async_mod.py").read_text(encoding="utf-8") == orig_src
