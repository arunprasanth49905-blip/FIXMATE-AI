"""Phase 3.2 tests for Python/JS/TS static analysis, Gemini analysis, and API persistence."""

import asyncio
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.gemini_analysis_service import GeminiAnalysisService, redact_secrets_from_source
from app.services.static_analysis_service import StaticAnalysisService


def test_python_static_analysis_valid_bugs_and_syntax() -> None:
    svc = StaticAnalysisService()

    clean_py = "def add(a: int, b: int) -> int:\n    return a + b\n"
    clean_findings, clean_err = svc.analyze_file("Python", clean_py)
    assert clean_err is False
    assert clean_findings == []

    buggy_py = (
        "import os\n"
        "def bad(items=[]):\n"
        "    unused_val = 42\n"
        "    if items == None:\n"
        "        return eval('1+1')\n"
        "    try:\n"
        "        f = open('x.txt')\n"
        "    except:\n"
        "        pass\n"
    )
    findings, err = svc.analyze_file("Python", buggy_py)
    assert err is False
    rule_ids = {f.rule_id for f in findings}
    assert {"PY004", "PY005", "PY003", "PY008", "PY002", "PY006", "PY007"}.issubset(rule_ids)

    bad_syntax_py = "def broken(:\n    pass\n"
    syn_findings, syn_err = svc.analyze_file("Python", bad_syntax_py)
    assert syn_err is True
    assert syn_findings[0].rule_id == "PY001"


def test_javascript_and_typescript_static_analysis() -> None:
    svc = StaticAnalysisService()

    clean_js = "const sum = (a, b) => a + b;\nexport default sum;\n"
    f_clean, e_clean = svc.analyze_file("JavaScript", clean_js)
    assert e_clean is False
    assert f_clean == []

    buggy_js = "var x = 1;\nif (x == '1') { eval('alert(1)'); }\n"
    f_js, e_js = svc.analyze_file("JavaScript", buggy_js)
    assert e_js is False
    assert {f.rule_id for f in f_js} >= {"JS002", "JS003", "JS004"}

    bad_js = "function f() { return (1 + 2; }\n"
    f_bad_js, e_bad_js = svc.analyze_file("JavaScript", bad_js)
    assert e_bad_js is True
    assert f_bad_js[0].rule_id == "JS001"

    buggy_ts = "// @ts-ignore\nexport function f(x: any) { return x!.value; }\n"
    f_ts, e_ts = svc.analyze_file("TypeScript", buggy_ts)
    assert e_ts is False
    assert {f.rule_id for f in f_ts} >= {"TS101", "TS102", "TS103"}

    bad_ts = "const s: string = 'unterminated;\n"
    f_bad_ts, e_bad_ts = svc.analyze_file("TypeScript", bad_ts)
    assert e_bad_ts is True
    assert f_bad_ts[0].rule_id == "TS001"


def test_secret_redaction_before_gemini_prompt(configured_settings: Settings) -> None:
    src = (
        'API_KEY = "AIzaFakeSecretKeyValue1234567890"\n'
        'password = "supersecret"\n'
        'PG_URL = "postgresql://appuser:pg_pass_123@db.internal:5432/prod"\n'
        'MYSQL_URL = "mysql+pymysql://admin:mysql_pw!9@localhost:3306/app"\n'
        'MONGO_URL = "mongodb+srv://svc:mongoSecret99@cluster0.example.net/db"\n'
        'AUTH_HDR = "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig"\n'
        'PUBLIC_URL = "https://api.example.com/v1/health"\n'
        'def add(a: int, b: int) -> int:\n'
        '    return a + b\n'
    )
    scrubbed = redact_secrets_from_source(src)
    assert "AIzaFakeSecretKeyValue1234567890" not in scrubbed
    assert "supersecret" not in scrubbed
    assert "pg_pass_123" not in scrubbed
    assert "mysql_pw!9" not in scrubbed
    assert "mongoSecret99" not in scrubbed
    assert "eyJhbGciOiJIUzI1NiJ9" not in scrubbed

    # Negative checks: ordinary code and non-credential URLs remain intact
    assert "https://api.example.com/v1/health" in scrubbed
    assert "def add(a: int, b: int) -> int:" in scrubbed

    svc = GeminiAnalysisService(configured_settings)
    prompt, included = svc._build_prompt([("app.py", "Python", src)])
    assert included == ["app.py"]
    for secret in (
        "AIzaFakeSecretKeyValue1234567890",
        "supersecret",
        "pg_pass_123",
        "mysql_pw!9",
        "mongoSecret99",
        "eyJhbGciOiJIUzI1NiJ9",
    ):
        assert secret not in prompt


@pytest.mark.asyncio
async def test_gemini_analysis_error_and_json_handling(configured_settings: Settings) -> None:
    svc = GeminiAnalysisService(configured_settings)
    sample = [("app.py", "Python", "print(1)\n")]

    # Valid structured JSON response
    valid_json = (
        '[{"relative_path": "app.py", "title": "Sample bug", '
        '"description": "Details", "severity": "high", "line_start": 1, "confidence": 0.9}]'
    )
    with patch.object(svc, "_call_gemini_sync", return_value=valid_json):
        res, status, err = await svc.analyze_files(sample)
    assert status == "completed"
    assert err is None
    assert len(res["app.py"]) == 1

    # Malformed JSON
    with patch.object(svc, "_call_gemini_sync", return_value="{not-valid-json"):
        res_bad, status_bad, _ = await svc.analyze_files(sample)
    assert status_bad == "failed"
    assert res_bad == {}

    # Timeout
    with patch.object(svc, "_call_gemini_sync", side_effect=TimeoutError("timeout")):
        _, status_to, _ = await svc.analyze_files(sample)
    assert status_to == "failed"

    # Quota 429
    with patch.object(svc, "_call_gemini_sync", side_effect=RuntimeError("429 RESOURCE_EXHAUSTED")):
        _, status_q, msg_q = await svc.analyze_files(sample)
    assert status_q == "failed"
    assert "quota" in (msg_q or "").lower()


def test_analyze_project_endpoint_static_fallback_and_persistence(
    client: TestClient, workspace_dir: Path
) -> None:
    proj_dir = workspace_dir / "analyze_proj"
    proj_dir.mkdir()
    (proj_dir / "buggy.py").write_text("def f(x=[]):\n    return eval('1')\n", encoding="utf-8")

    proj = client.post(
        "/api/v1/projects",
        json={"name": "analyze-proj", "root_path": str(proj_dir)},
    ).json()
    pid = proj["id"]

    # Missing scan -> 400
    no_files_resp = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False})
    assert no_files_resp.status_code == 400
    assert no_files_resp.json()["error"]["code"] == "NO_INDEXED_FILES"

    # Scan then analyze with Gemini unconfigured -> static findings still saved, partial status
    client.post(f"/api/v1/projects/{pid}/scan-files")
    run1 = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": True})
    assert run1.status_code == 201
    a1 = run1.json()
    assert a1["status"] == "partial"
    assert a1["gemini_status"] == "unavailable"
    assert a1["total_files_scanned"] == 1
    assert a1["total_findings"] >= 2

    # Second run preserves first run in history
    run2 = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False})
    assert run2.status_code == 201
    assert run2.json()["status"] == "completed"
    assert run2.json()["gemini_status"] == "not_requested"

    history = client.get(f"/api/v1/analyses?project_id={pid}").json()
    assert len(history) == 2

    findings = client.get(f"/api/v1/projects/{pid}/findings").json()
    assert len(findings) >= 4
    assert findings[0]["relative_path"] == "buggy.py"
    assert findings[0]["language"] == "Python"
    assert findings[0]["detection_source"] == "Static Analysis"

    # Invalid project ID -> 404
    missing = client.post("/api/v1/projects/99999/analyze", json={"use_gemini": False})
    assert missing.status_code == 404
