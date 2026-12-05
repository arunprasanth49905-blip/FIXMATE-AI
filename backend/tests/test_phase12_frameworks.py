"""Phase 12.2–12.5 & 12.9: Framework-aware unit/integration tests and repair lifecycle compatibility."""

import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from tests.conftest import TEST_ADMIN_PASSWORD, login_test_client

from app.core.config import Settings
from app.main import create_app
from app.services.gemini_repair_service import GeminiRepairService
from app.services.static_analysis_service import StaticAnalysisService


def test_phase12_react_rules_positive_and_negative() -> None:
    svc = StaticAnalysisService()

    # Non-React file must not trigger REACT* rules
    non_react = "function helper() { return useState(0); }\n"
    f_nr, _ = svc.analyze_file("JavaScript", non_react)
    assert [f for f in f_nr if f.rule_id and f.rule_id.startswith("REACT")] == []

    # Valid custom hook + cleanup + inner async effect -> zero REACT* findings
    clean_tsx = (
        "import { useEffect, useState } from 'react';\n"
        "export function useProfile() {\n"
        "  const [user, setUser] = useState<string>('');\n"
        "  useEffect(() => {\n"
        "    async function load() { setUser('alice'); }\n"
        "    void load();\n"
        "    const id = setInterval(() => {}, 5000);\n"
        "    return () => clearInterval(id);\n"
        "  }, []);\n"
        "  return user;\n"
        "}\n"
    )
    f_clean, _ = svc.analyze_file("TypeScript", clean_tsx)
    assert [f for f in f_clean if f.rule_id and f.rule_id.startswith("REACT")] == []


def test_phase12_fastapi_and_sqlalchemy_aliases_positive_and_negative() -> None:
    svc = StaticAnalysisService()

    # Aliased FastAPI + SQLAlchemy imports
    pos_py = (
        "import time as t\n"
        "from fastapi import FastAPI as FA, HTTPException as HExc, Depends as Dep\n"
        "from sqlalchemy import text as sql_text\n"
        "app = FA()\n"
        "def get_u():\n    return 'u'\n"
        "@app.get('/q')\n"
        "async def run_q(name: str):\n"
        "    t.sleep(0.1)\n"
        "    u = Dep(get_u)\n"
        "    q = sql_text(f'SELECT * FROM t WHERE name = {name}')\n"
        "    return HExc(status_code=400)\n"
    )
    findings, parse_failed = svc.analyze_file("Python", pos_py)
    assert parse_failed is False
    rules = {f.rule_id for f in findings}
    assert {"FASTAPI001", "FASTAPI003", "FASTAPI004", "SQLA002"} <= rules


def test_phase12_repair_lifecycle_compatibility_with_fastapi003(tmp_path: Path) -> None:
    ws = tmp_path.resolve() / "ws"
    proj_dir = ws / "p12_repair"
    proj_dir.mkdir(parents=True)

    db_file = tmp_path.resolve() / "p12_repair.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        gemini_api_key="AIzaFakePhase12RepairKey1234567890",
        gemini_model="gemini-2.5-flash",
        allowed_workspace_roots=[str(ws)],
        admin_password=TEST_ADMIN_PASSWORD,
    )
    app = create_app(settings)
    orig_src = (
        "from fastapi import FastAPI, HTTPException\n"
        "app = FastAPI()\n"
        "@app.get('/x')\n"
        "def get_x():\n"
        "    return HTTPException(status_code=404)\n"
    )
    fixed_src = (
        "from fastapi import FastAPI, HTTPException\n"
        "app = FastAPI()\n"
        "@app.get('/x')\n"
        "def get_x():\n"
        "    raise HTTPException(status_code=404)\n"
    )
    with TestClient(app) as client:
        login_test_client(client)
        pid = client.post(
            "/api/v1/projects", json={"name": "p12-repair", "root_path": str(proj_dir)}
        ).json()["id"]
        created = client.post(
            f"/api/v1/projects/{pid}/files/create",
            json={"relative_path": "api.py", "content": orig_src},
        ).json()

        run = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()
        findings = client.get(f"/api/v1/analyses/{run['id']}/findings").json()
        fid = next(f["id"] for f in findings if f["rule_id"] == "FASTAPI003")

        repair_payload = json.dumps(
            {
                "summary": "Raise HTTPException instead of returning it",
                "explanation": "FastAPI requires raising HTTPException.",
                "expected_impact": "Returns proper 404 HTTP response.",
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
        assert (proj_dir / "api.py").read_text(encoding="utf-8") == orig_src

        assert client.get(f"/api/v1/repairs/{rid}/preview").status_code == 200
        assert client.post(f"/api/v1/repairs/{rid}/approve", json={"notes": "ok"}).status_code == 200
        applied = client.post(
            f"/api/v1/repairs/{rid}/apply",
            json={"expected_original_sha256": created["sha256_hash"]},
        )
        assert applied.status_code == 200
        assert (proj_dir / "api.py").read_text(encoding="utf-8") == fixed_src

        verified = client.post(f"/api/v1/repairs/{rid}/verify")
        assert verified.status_code == 200
        assert verified.json()["verification_status"] == "passed"

        rolled = client.post(
            f"/api/v1/repairs/{rid}/rollback",
            json={"expected_current_sha256": applied.json()["proposed_sha256"]},
        )
        assert rolled.status_code == 200
        assert (proj_dir / "api.py").read_text(encoding="utf-8") == orig_src
