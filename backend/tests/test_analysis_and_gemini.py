"""Phase 3.2 tests for Python/JS/TS static analysis, Gemini analysis, and API persistence."""

import asyncio
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from tests.conftest import TEST_ADMIN_PASSWORD, login_test_client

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


def test_selected_file_and_project_scope_isolation_and_history(
    client: TestClient, workspace_dir: Path
) -> None:
    proj_dir = workspace_dir / "scope_isolation_proj"
    proj_dir.mkdir()
    (proj_dir / "syntax_error_test.py").write_text("def broken(:\n    pass\n", encoding="utf-8")
    (proj_dir / "syntax_error_test.js").write_text("function f() { return (1 + 2; }\n", encoding="utf-8")
    (proj_dir / "clean.py").write_text("def ok(a: int) -> int:\n    return a + 1\n", encoding="utf-8")

    proj = client.post(
        "/api/v1/projects",
        json={"name": "CodeEditor_Test01", "root_path": str(proj_dir)},
    ).json()
    pid = proj["id"]

    client.post(f"/api/v1/projects/{pid}/scan-files")
    files = {f["relative_path"]: f for f in client.get(f"/api/v1/projects/{pid}/files").json()}

    # 1. Project-wide analysis includes findings from all eligible files
    run_full_1 = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False})
    assert run_full_1.status_code == 201
    a_full_1 = run_full_1.json()
    # Syntax errors in user code are valid findings, not analyzer failures -> completed
    assert a_full_1["status"] == "completed"
    assert a_full_1["total_files_scanned"] == 3
    assert a_full_1["total_findings"] == 2
    full_1_findings = client.get(f"/api/v1/analyses/{a_full_1['id']}/findings").json()
    assert {f["relative_path"] for f in full_1_findings} == {
        "syntax_error_test.py",
        "syntax_error_test.js",
    }
    for f in full_1_findings:
        assert f["analysis_id"] == a_full_1["id"]
        assert f["project_id"] == pid
        assert f["project_file_id"] == files[f["relative_path"]]["id"]

    # 2. Selected-file analysis only analyzes the selected file (no findings from other files)
    run_sel_js = client.post(
        f"/api/v1/projects/{pid}/analyze",
        json={"use_gemini": False, "file_ids": [files["syntax_error_test.js"]["id"]]},
    )
    assert run_sel_js.status_code == 201
    a_sel_js = run_sel_js.json()
    assert a_sel_js["trigger_source"] == "selected_file"
    assert a_sel_js["total_files_scanned"] == 1
    assert a_sel_js["total_findings"] == 1
    sel_js_findings = client.get(f"/api/v1/analyses/{a_sel_js['id']}/findings").json()
    assert len(sel_js_findings) == 1
    assert sel_js_findings[0]["relative_path"] == "syntax_error_test.js"
    assert sel_js_findings[0]["analysis_id"] == a_sel_js["id"]

    # 3. Create a new file and analyze ONLY the new file -> no findings from previous files, history intact
    new_file = client.post(
        f"/api/v1/projects/{pid}/files/create",
        json={"relative_path": "new_buggy.py", "content": "def g(x=[]):\n    return x\n"},
    ).json()
    run_new = client.post(
        f"/api/v1/projects/{pid}/analyze",
        json={"use_gemini": False, "file_ids": [new_file["id"]]},
    )
    assert run_new.status_code == 201
    a_new = run_new.json()
    assert a_new["total_files_scanned"] == 1
    assert a_new["total_findings"] == 1
    new_findings = client.get(f"/api/v1/analyses/{a_new['id']}/findings").json()
    assert len(new_findings) == 1
    assert new_findings[0]["relative_path"] == "new_buggy.py"
    assert new_findings[0]["project_file_id"] == new_file["id"]
    assert new_findings[0]["analysis_id"] == a_new["id"]

    # 4. Repeated project-wide analysis re-detects legitimate findings & preserves all prior runs
    run_full_2 = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False})
    assert run_full_2.status_code == 201
    a_full_2 = run_full_2.json()
    assert a_full_2["total_files_scanned"] == 4
    assert a_full_2["total_findings"] == 3
    full_2_findings = client.get(f"/api/v1/analyses/{a_full_2['id']}/findings").json()
    assert {f["relative_path"] for f in full_2_findings} == {
        "syntax_error_test.py",
        "syntax_error_test.js",
        "new_buggy.py",
    }

    # Previous analysis records remain untouched
    assert client.get(f"/api/v1/analyses/{a_full_1['id']}/findings").json() == full_1_findings
    history = client.get(f"/api/v1/analyses?project_id={pid}").json()
    assert len(history) == 4

    # Invalid/empty file_ids rejected (400 INVALID_FILE_SCOPE)
    empty_scope = client.post(
        f"/api/v1/projects/{pid}/analyze",
        json={"use_gemini": False, "file_ids": []},
    )
    assert empty_scope.status_code == 400
    assert empty_scope.json()["error"]["code"] == "INVALID_FILE_SCOPE"

    bad_scope = client.post(
        f"/api/v1/projects/{pid}/analyze",
        json={"use_gemini": False, "file_ids": [999999]},
    )
    assert bad_scope.status_code == 400
    assert bad_scope.json()["error"]["code"] == "INVALID_FILE_SCOPE"


def test_gemini_completion_and_failure_statuses_and_deduplication(
    tmp_path: Path,
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    proj_dir = ws / "gemini_status_proj"
    proj_dir.mkdir()
    (proj_dir / "syntax_err.py").write_text("def broken(:\n    pass\n", encoding="utf-8")
    (proj_dir / "valid_bug.py").write_text("def f(x=[]):\n    return x\n", encoding="utf-8")

    db_file = tmp_path / "gemini_status.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        gemini_api_key="AIzaFakeKeyValueForTesting1234567890",
        gemini_model="gemini-2.5-flash",
        cors_origins=["http://localhost:5173"],
        allowed_workspace_roots=[str(ws)],
        admin_password=TEST_ADMIN_PASSWORD,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        login_test_client(client)
        proj = client.post(
            "/api/v1/projects",
            json={"name": "gemini-status-proj", "root_path": str(proj_dir)},
        ).json()
        pid = proj["id"]
        client.post(f"/api/v1/projects/{pid}/scan-files")

        # 1. Gemini succeeds (even with duplicate finding and syntax error in another file) -> status == "completed"
        gemini_json = (
            '[{"relative_path": "valid_bug.py", "title": "Mutable default argument", '
            '"description": "Dup of static PY002", "severity": "medium", "category": "bug", "line_start": 1, "confidence": 0.9},'
            '{"relative_path": "valid_bug.py", "title": "Mutable default argument", '
            '"description": "Exact duplicate within same run", "severity": "medium", "category": "ai-review", "line_start": 1, "confidence": 0.9},'
            '{"relative_path": "valid_bug.py", "title": "Additional AI observation", '
            '"description": "Distinct finding on line 2", "severity": "low", "category": "style", "line_start": 2, "confidence": 0.8}]'
        )
        with patch.object(GeminiAnalysisService, "_call_gemini_sync", return_value=gemini_json):
            ok_run = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": True})
        assert ok_run.status_code == 201
        ok_body = ok_run.json()
        assert ok_body["status"] == "completed"
        assert ok_body["gemini_status"] == "completed"
        assert ok_body["error_message"] is None
        # 1 syntax error + 1 static mutable-default + 2 distinct AI findings (1 duplicate AI item dropped)
        assert ok_body["total_findings"] == 4

        # 2. Gemini upstream error -> status == "partial", gemini_status == "failed", static findings preserved
        with patch.object(
            GeminiAnalysisService,
            "_call_gemini_sync",
            side_effect=RuntimeError("503 Service Unavailable"),
        ):
            fail_run = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": True})
        assert fail_run.status_code == 201
        fail_body = fail_run.json()
        assert fail_body["status"] == "partial"
        assert fail_body["gemini_status"] == "failed"
        assert "upstream error" in (fail_body["error_message"] or "").lower()
        # Static findings (syntax_err.py + valid_bug.py PY002) are still preserved
        assert fail_body["total_findings"] == 2
        fail_findings = client.get(f"/api/v1/analyses/{fail_body['id']}/findings").json()
        assert len(fail_findings) == 2
        assert all(f["detection_source"] == "Static Analysis" for f in fail_findings)


def test_analysis_history_filtering_preserves_db_and_excludes_zero_findings(
    client: TestClient, workspace_dir: Path
) -> None:
    proj_dir = workspace_dir / "history_filter_proj"
    proj_dir.mkdir()
    (proj_dir / "clean.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")

    proj = client.post(
        "/api/v1/projects",
        json={"name": "history-filter-proj", "root_path": str(proj_dir)},
    ).json()
    pid = proj["id"]
    client.post(f"/api/v1/projects/{pid}/scan-files")

    # 1. Zero-finding analysis -> stored in DB, excluded from only_with_findings=true
    clean_run = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()
    assert clean_run["status"] == "completed"
    assert clean_run["total_findings"] == 0
    assert client.get(f"/api/v1/analyses/{clean_run['id']}/findings").json() == []
    assert len(client.get(f"/api/v1/analyses?project_id={pid}").json()) == 1
    assert client.get(f"/api/v1/analyses?project_id={pid}&only_with_findings=true").json() == []

    # 2. Add a buggy file -> mixed project (1 clean + 1 buggy)
    (proj_dir / "buggy.py").write_text("def bad(items=[]):\n    return items\n", encoding="utf-8")
    client.post(f"/api/v1/projects/{pid}/scan-files")

    run1 = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()
    assert run1["total_files_scanned"] == 2
    assert run1["total_findings"] == 1
    run1_findings = client.get(f"/api/v1/analyses/{run1['id']}/findings").json()
    assert [f["relative_path"] for f in run1_findings] == ["buggy.py"]

    # 3. Repeated analysis with findings -> separate history entry preserved
    run2 = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()
    assert run2["id"] != run1["id"]
    assert run2["total_findings"] == 1

    # Visible history has only the 2 runs with findings; all 3 remain in DB
    visible_history = client.get(
        f"/api/v1/analyses?project_id={pid}&only_with_findings=true"
    ).json()
    assert [h["id"] for h in visible_history] == [run2["id"], run1["id"]]
    assert len(client.get(f"/api/v1/analyses?project_id={pid}").json()) == 3

    # 4. Infrastructure failure (unreadable binary-only file) -> status == "failed", excluded from visible history
    bin_file = client.post(
        f"/api/v1/projects/{pid}/files/create",
        json={"relative_path": "broken.py", "content": "x = 1\n"},
    ).json()
    (proj_dir / "broken.py").write_bytes(b"\x00\x01\x02")
    failed_run = client.post(
        f"/api/v1/projects/{pid}/analyze",
        json={"use_gemini": False, "file_ids": [bin_file["id"]]},
    ).json()
    assert failed_run["status"] == "failed"
    assert failed_run["total_findings"] == 0
    visible_after_fail = client.get(
        f"/api/v1/analyses?project_id={pid}&only_with_findings=true"
    ).json()
    assert [h["id"] for h in visible_after_fail] == [run2["id"], run1["id"]]
