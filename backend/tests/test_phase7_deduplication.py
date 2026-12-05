"""Phase 7.1.3 tests: precise finding deduplication, stability, and Phase 4 compatibility."""

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from tests.conftest import TEST_ADMIN_PASSWORD, login_test_client

from app.core.config import Settings
from app.main import create_app
from app.services.analysis_types import DetectedFinding
from app.services.code_analysis_service import CodeAnalysisService
from app.services.gemini_analysis_service import GeminiAnalysisService
from app.services.gemini_repair_service import GeminiRepairService


def _finding(**overrides) -> DetectedFinding:
    base = dict(
        rule_id="PY004",
        title="Mutable default argument",
        description="Default mutable value is shared across calls.",
        severity="high",
        category="bug",
        line_start=1,
        line_end=1,
        column_number=1,
        confidence=0.95,
        detection_source="Static Analysis",
        suggested_resolution="Use None and initialize inside the function.",
    )
    base.update(overrides)
    return DetectedFinding(**base)


def test_deduplication_preserves_distinct_same_line_and_category_findings() -> None:
    # 1. Same line and category, different rule IDs -> both preserved
    static_a = _finding(rule_id="PY004", title="Mutable default argument in 'f'")
    gemini_distinct = _finding(
        rule_id=None,
        title="Unchecked division by zero in fallback",
        description="Denominator may be zero.",
        detection_source="Gemini AI",
        category="bug",
        line_start=1,
    )
    merged = CodeAnalysisService._deduplicate_findings([static_a, gemini_distinct])
    assert len(merged) == 2
    assert [f.title for f in merged] == [
        "Mutable default argument in 'f'",
        "Unchecked division by zero in fallback",
    ]

    # 2. Same rule and location, materially different messages -> both preserved
    py014_a = _finding(
        rule_id="PY014",
        title="Local variable 'a' read before assignment",
        category="logic-bug",
        line_start=5,
    )
    py014_b = _finding(
        rule_id="PY014",
        title="Local variable 'b' read before assignment",
        category="logic-bug",
        line_start=5,
    )
    merged_same_rule = CodeAnalysisService._deduplicate_findings([py014_a, py014_b])
    assert len(merged_same_rule) == 2


def test_deduplication_suppresses_exact_and_semantic_duplicates_and_handles_none_fields() -> None:
    # Exact duplicate from two sources
    static_item = _finding(rule_id="PY004", title="Mutable default argument", line_start=3)
    gemini_exact = _finding(
        rule_id=None,
        title="Mutable default argument",
        detection_source="Gemini AI",
        line_start=3,
    )
    assert len(CodeAnalysisService._deduplicate_findings([static_item, gemini_exact])) == 1

    # Semantic duplicate across Static & Gemini (same line & category, paraphrased title)
    static_titled = _finding(
        rule_id="PY004",
        title="Mutable default argument in 'build'",
        category="reliability",
        line_start=4,
    )
    gemini_para = _finding(
        rule_id=None,
        title="Mutable default argument",
        category="reliability",
        detection_source="Gemini AI",
        line_start=4,
    )
    assert len(CodeAnalysisService._deduplicate_findings([static_titled, gemini_para])) == 1

    # Missing optional fields (rule_id=None, line_start=None, etc.)
    none_a = _finding(
        rule_id=None,
        title="Module-level missing docstring",
        category="style",
        line_start=None,
        line_end=None,
        column_number=None,
        suggested_resolution=None,
        detection_source="Gemini AI",
    )
    none_b = _finding(
        rule_id=None,
        title="Unused global configuration flag",
        category="style",
        line_start=None,
        line_end=None,
        column_number=None,
        suggested_resolution=None,
        detection_source="Gemini AI",
    )
    none_dup = _finding(
        rule_id=None,
        title="Module-level missing docstring",
        category="style",
        line_start=None,
        line_end=None,
        column_number=None,
        suggested_resolution=None,
        detection_source="Gemini AI",
    )
    res_none = CodeAnalysisService._deduplicate_findings([none_a, none_b, none_dup])
    assert [f.title for f in res_none] == [
        "Module-level missing docstring",
        "Unused global configuration flag",
    ]


def test_end_to_end_deduplication_different_files_selected_scope_and_phase4_repair(
    tmp_path: Path,
) -> None:
    ws = tmp_path.resolve() / "ws"
    proj_dir = ws / "dedup_e2e"
    proj_dir.mkdir(parents=True)
    (proj_dir / "a.py").write_text("def f(x=[]):\n    return x\n", encoding="utf-8")
    (proj_dir / "b.py").write_text("def f(x=[]):\n    return x\n", encoding="utf-8")

    db_file = tmp_path.resolve() / "dedup.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        gemini_api_key="AIzaFakePhase7DedupKey1234567890",
        gemini_model="gemini-2.5-flash",
        allowed_workspace_roots=[str(ws)],
        admin_password=TEST_ADMIN_PASSWORD,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        login_test_client(client)
        pid = client.post(
            "/api/v1/projects", json={"name": "dedup-e2e", "root_path": str(proj_dir)}
        ).json()["id"]
        client.post(f"/api/v1/projects/{pid}/scan-files")
        files_meta = {f["relative_path"]: f for f in client.get(f"/api/v1/projects/{pid}/files").json()}
        files = {k: v["id"] for k, v in files_meta.items()}

        # Full-project: identical content in a.py and b.py must BOTH be preserved;
        # distinct Gemini finding on line 1 with same category ('logic-bug') must be preserved;
        # semantic duplicate on a.py line 1 must be suppressed.
        gemini_json = (
            '[{"relative_path": "a.py", "title": "Mutable default argument", '
            '"description": "Dup of PY004", "severity": "medium", "category": "logic-bug", "line_start": 1, "confidence": 0.9},'
            '{"relative_path": "a.py", "title": "Function lacks return type annotation", '
            '"description": "Distinct issue on line 1", "severity": "low", "category": "logic-bug", "line_start": 1, "confidence": 0.8}]'
        )
        with patch.object(GeminiAnalysisService, "_call_gemini_sync", return_value=gemini_json):
            full_run = client.post(
                f"/api/v1/projects/{pid}/analyze", json={"use_gemini": True}
            ).json()

        full_findings = client.get(f"/api/v1/analyses/{full_run['id']}/findings").json()
        assert len(full_findings) == 3  # a.py PY004 + a.py distinct AI + b.py PY004
        assert sorted(f["relative_path"] for f in full_findings) == ["a.py", "a.py", "b.py"]

        # Selected-file scope on a.py preserves only a.py findings (2 findings)
        with patch.object(GeminiAnalysisService, "_call_gemini_sync", return_value=gemini_json):
            sel_run = client.post(
                f"/api/v1/projects/{pid}/analyze",
                json={"use_gemini": True, "file_ids": [files["a.py"]]},
            ).json()
        sel_findings = client.get(f"/api/v1/analyses/{sel_run['id']}/findings").json()
        assert len(sel_findings) == 2
        assert all(f["relative_path"] == "a.py" for f in sel_findings)

        # Phase 4 repair compatibility on preserved finding
        target_finding_id = sel_findings[0]["id"]
        repair_payload = (
            '{"summary": "Avoid mutable default", '
            '"explanation": "Initialize inside function.", '
            '"expected_impact": "Safe calls.", '
            '"potential_risks": "None.", '
            '"verification_recommendations": "Re-run analysis.", '
            '"proposed_content": "def f(x=None):\\n    if x is None:\\n        x = []\\n    return x\\n"}'
        )
        with patch.object(GeminiRepairService, "_call_gemini_sync", return_value=repair_payload):
            rep = client.post(
                "/api/v1/repairs/generate",
                json={
                    "project_id": pid,
                    "file_id": files["a.py"],
                    "analysis_id": sel_run["id"],
                    "finding_id": target_finding_id,
                    "expected_sha256": files_meta["a.py"]["sha256_hash"],
                },
            )
        assert rep.status_code == 201
        assert rep.json()["approval_status"] == "awaiting_approval"
