"""Comprehensive Phase 4 backend tests for AI-assisted Code Repair lifecycle."""

import hashlib
import json
from pathlib import Path
import stat
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from tests.conftest import TEST_ADMIN_PASSWORD, login_test_client

from app.core.config import Settings
from app.core.exceptions import AppException
from app.main import create_app
from app.services.gemini_repair_service import GeminiRepairService


def _setup_project_and_finding(
    client: TestClient,
    workspace_dir: Path,
    *,
    name: str = "repair-proj",
    filename: str = "app.py",
    content: str = "def f(items=[]):\n    return items\n",
) -> tuple[int, int, int, int, str]:
    proj_dir = workspace_dir / name
    proj_dir.mkdir(parents=True, exist_ok=True)
    proj = client.post(
        "/api/v1/projects",
        json={"name": name, "root_path": str(proj_dir), "language": "Python"},
    ).json()
    pid = proj["id"]

    created = client.post(
        f"/api/v1/projects/{pid}/files/create",
        json={"relative_path": filename, "content": content},
    ).json()
    fid = created["id"]
    sha = created["sha256_hash"]

    analysis = client.post(
        f"/api/v1/projects/{pid}/analyze",
        json={"use_gemini": False, "file_ids": [fid]},
    ).json()
    aid = analysis["id"]

    findings = client.get(f"/api/v1/analyses/{aid}/findings").json()
    assert len(findings) >= 1
    finding_id = findings[0]["id"]
    return pid, fid, aid, finding_id, sha


def _make_configured_client(tmp_path: Path) -> tuple[TestClient, Path]:
    ws = tmp_path / "ws"
    ws.mkdir(parents=True, exist_ok=True)
    db_file = tmp_path / "phase4_test.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        gemini_api_key="AIzaFakePhase4SecretKeyValue1234567890",
        gemini_model="gemini-2.5-flash",
        cors_origins=["http://localhost:5173"],
        allowed_workspace_roots=[str(ws)],
        admin_password=TEST_ADMIN_PASSWORD,
    )
    app = create_app(settings)
    return TestClient(app), ws


def test_repair_lifecycle_generate_preview_approve_apply_verify_rollback(tmp_path: Path) -> None:
    test_client, ws = _make_configured_client(tmp_path)
    with test_client as client:
        login_test_client(client)
        orig_code = "def f(items=[]):\n    return items\n"
        fixed_code = "def f(items=None):\n    if items is None:\n        items = []\n    return items\n"
        pid, fid, aid, finding_id, orig_sha = _setup_project_and_finding(
            client, ws, content=orig_code
        )

        # 1. Valid repair generation with secret redaction check
        captured_prompts: list[str] = []

        def fake_gemini(_self, prompt: str) -> str:
            captured_prompts.append(prompt)
            return json.dumps(
                {
                    "summary": "Avoid mutable default argument",
                    "explanation": "Use None default and initialize list inside function.",
                    "expected_impact": "Prevents shared state across calls.",
                    "potential_risks": "None expected.",
                    "verification_recommendations": "Re-run static analyzer.",
                    "proposed_content": fixed_code,
                }
            )

        with patch.object(GeminiRepairService, "_call_gemini_sync", fake_gemini):
            gen = client.post(
                "/api/v1/repairs/generate",
                json={
                    "project_id": pid,
                    "file_id": fid,
                    "analysis_id": aid,
                    "finding_id": finding_id,
                    "expected_sha256": orig_sha,
                },
            )
        assert gen.status_code == 201
        repair = gen.json()
        rid = repair["id"]
        assert repair["approval_status"] == "awaiting_approval"
        assert repair["application_status"] == "not_applied"
        assert repair["verification_status"] == "not_verified"
        assert repair["original_sha256"] == orig_sha
        assert repair["proposed_sha256"] == hashlib.sha256(fixed_code.encode("utf-8")).hexdigest()
        assert "AIzaFakePhase4SecretKeyValue1234567890" not in captured_prompts[0]

        # Source file must NOT be modified yet
        disk_before = client.get(f"/api/v1/projects/{pid}/files/{fid}/content").json()
        assert disk_before["content"] == orig_code

        # 2. Preview & Diff
        prev = client.get(f"/api/v1/repairs/{rid}/preview")
        assert prev.status_code == 200
        prev_body = prev.json()
        assert prev_body["original_content"] == orig_code
        assert prev_body["proposed_content"] == fixed_code
        assert prev_body["added_lines"] >= 3
        assert prev_body["removed_lines"] >= 1
        assert "--- a/app.py" in prev_body["unified_diff"]

        # 3. Unapproved apply rejected (409)
        unapproved_apply = client.post(
            f"/api/v1/repairs/{rid}/apply",
            json={"expected_original_sha256": orig_sha},
        )
        assert unapproved_apply.status_code == 409
        assert unapproved_apply.json()["error"]["code"] == "REPAIR_NOT_APPROVED"

        # 4. Approve -> Apply
        app_resp = client.post(f"/api/v1/repairs/{rid}/approve", json={"notes": "Looks good"})
        assert app_resp.status_code == 200
        assert app_resp.json()["approval_status"] == "approved"

        # Stale SHA-256 apply rejected (409)
        stale_apply = client.post(
            f"/api/v1/repairs/{rid}/apply",
            json={"expected_original_sha256": "0" * 64},
        )
        assert stale_apply.status_code == 409
        assert stale_apply.json()["error"]["code"] == "STALE_FILE_CONFLICT"

        applied = client.post(
            f"/api/v1/repairs/{rid}/apply",
            json={"expected_original_sha256": orig_sha},
        )
        assert applied.status_code == 200
        applied_body = applied.json()
        assert applied_body["application_status"] == "applied"
        assert applied_body["applied_at"] is not None

        # Duplicate apply rejected (409)
        dup_apply = client.post(
            f"/api/v1/repairs/{rid}/apply",
            json={"expected_original_sha256": orig_sha},
        )
        assert dup_apply.status_code == 409
        assert dup_apply.json()["error"]["code"] == "REPAIR_ALREADY_APPLIED"

        # Disk matches fixed_code
        disk_after = client.get(f"/api/v1/projects/{pid}/files/{fid}/content").json()
        assert disk_after["content"] == fixed_code

        # 5. Verify -> Passed
        ver = client.post(f"/api/v1/repairs/{rid}/verify")
        assert ver.status_code == 200
        ver_body = ver.json()
        assert ver_body["verification_status"] == "passed"
        assert ver_body["target_finding_resolved"] is True
        assert ver_body["remaining_findings_count"] == 0

        # 6. Rollback -> restores original code, duplicate rollback rejected
        rb = client.post(
            f"/api/v1/repairs/{rid}/rollback",
            json={"expected_current_sha256": applied_body["proposed_sha256"]},
        )
        assert rb.status_code == 200
        assert rb.json()["application_status"] == "rolled_back"
        assert rb.json()["rolled_back_at"] is not None

        disk_rolled = client.get(f"/api/v1/projects/{pid}/files/{fid}/content").json()
        assert disk_rolled["content"] == orig_code

        dup_rb = client.post(
            f"/api/v1/repairs/{rid}/rollback",
            json={"expected_current_sha256": applied_body["proposed_sha256"]},
        )
        assert dup_rb.status_code == 409
        assert dup_rb.json()["error"]["code"] == "REPAIR_ALREADY_ROLLED_BACK"

        # Audit history preserved
        hist = client.get(f"/api/v1/repairs/{rid}/history").json()
        actions = [h["action"] for h in hist]
        assert actions == ["generated", "approved", "applied", "verified_passed", "rolled_back"]


def test_repair_generation_validation_errors_and_gemini_failures(tmp_path: Path) -> None:
    test_client, ws = _make_configured_client(tmp_path)
    with test_client as client:
        login_test_client(client)
        pid, fid, aid, finding_id, orig_sha = _setup_project_and_finding(client, ws, name="val-proj")
        pid2, fid2, aid2, finding2, _ = _setup_project_and_finding(client, ws, name="other-proj")

        # Missing project / file / mismatched relationships
        assert (
            client.post(
                "/api/v1/repairs/generate",
                json={"project_id": 9999, "file_id": fid, "analysis_id": aid, "finding_id": finding_id},
            ).status_code
            == 404
        )
        assert (
            client.post(
                "/api/v1/repairs/generate",
                json={"project_id": pid, "file_id": fid2, "analysis_id": aid, "finding_id": finding_id},
            ).status_code
            == 404
        )
        assert (
            client.post(
                "/api/v1/repairs/generate",
                json={"project_id": pid, "file_id": fid, "analysis_id": aid2, "finding_id": finding_id},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/v1/repairs/generate",
                json={"project_id": pid, "file_id": fid, "analysis_id": aid, "finding_id": finding2},
            ).status_code
            == 400
        )

        # Stale SHA-256 on generate -> 409
        stale = client.post(
            "/api/v1/repairs/generate",
            json={
                "project_id": pid,
                "file_id": fid,
                "analysis_id": aid,
                "finding_id": finding_id,
                "expected_sha256": "0" * 64,
            },
        )
        assert stale.status_code == 409

        # Invalid Gemini JSON -> 502 INVALID_REPAIR_OUTPUT
        with patch.object(GeminiRepairService, "_call_gemini_sync", return_value="{bad"):
            bad_json = client.post(
                "/api/v1/repairs/generate",
                json={"project_id": pid, "file_id": fid, "analysis_id": aid, "finding_id": finding_id},
            )
        assert bad_json.status_code == 502
        assert bad_json.json()["error"]["code"] == "INVALID_REPAIR_OUTPUT"

        # Identical proposed_content -> 502
        with patch.object(
            GeminiRepairService,
            "_call_gemini_sync",
            return_value=json.dumps(
                {
                    "summary": "No-op",
                    "explanation": "Same code",
                    "proposed_content": "def f(items=[]):\n    return items\n",
                }
            ),
        ):
            noop = client.post(
                "/api/v1/repairs/generate",
                json={"project_id": pid, "file_id": fid, "analysis_id": aid, "finding_id": finding_id},
            )
        assert noop.status_code == 502

        # Gemini timeout -> 504 GEMINI_TIMEOUT
        with patch.object(GeminiRepairService, "_call_gemini_sync", side_effect=TimeoutError("to")):
            to_resp = client.post(
                "/api/v1/repairs/generate",
                json={"project_id": pid, "file_id": fid, "analysis_id": aid, "finding_id": finding_id},
            )
        assert to_resp.status_code == 504
        assert to_resp.json()["error"]["code"] == "GEMINI_TIMEOUT"

        # Gemini upstream error with secret scrubbing -> 502
        with patch.object(
            GeminiRepairService,
            "_call_gemini_sync",
            side_effect=RuntimeError("Upstream failure key=AIzaFakePhase4SecretKeyValue1234567890"),
        ):
            up_resp = client.post(
                "/api/v1/repairs/generate",
                json={"project_id": pid, "file_id": fid, "analysis_id": aid, "finding_id": finding_id},
            )
        assert up_resp.status_code == 502
        assert "AIzaFakePhase4SecretKeyValue1234567890" not in up_resp.json()["error"]["message"]


def test_repair_reject_concurrent_edit_atomic_failure_and_verification_outcomes(tmp_path: Path) -> None:
    test_client, ws = _make_configured_client(tmp_path)
    with test_client as client:
        login_test_client(client)
        orig_code = "def f(items=[]):\n    return items\n"
        still_buggy = "def f(items=[]):\n    x = 1\n    return items\n"
        syntax_err_code = "def f(:\n    pass\n"

        pid, fid, aid, finding_id, orig_sha = _setup_project_and_finding(
            client, ws, name="edge-proj", content=orig_code
        )

        # 1. Reject repair leaves file untouched and cannot be applied
        with patch.object(
            GeminiRepairService,
            "_call_gemini_sync",
            return_value=json.dumps(
                {"summary": "Fix", "explanation": "Exp", "proposed_content": still_buggy}
            ),
        ):
            r_rej = client.post(
                "/api/v1/repairs/generate",
                json={"project_id": pid, "file_id": fid, "analysis_id": aid, "finding_id": finding_id},
            ).json()

        rej = client.post(f"/api/v1/repairs/{r_rej['id']}/reject")
        assert rej.status_code == 200
        assert rej.json()["approval_status"] == "rejected"
        assert (
            client.post(
                f"/api/v1/repairs/{r_rej['id']}/apply",
                json={"expected_original_sha256": orig_sha},
            ).status_code
            == 409
        )

        # 2. Generate repair -> verify failed (target finding still present) -> user edits file -> rollback rejected
        with patch.object(
            GeminiRepairService,
            "_call_gemini_sync",
            return_value=json.dumps(
                {"summary": "Partial fix", "explanation": "Still has bug", "proposed_content": still_buggy}
            ),
        ):
            r_fail = client.post(
                "/api/v1/repairs/generate",
                json={"project_id": pid, "file_id": fid, "analysis_id": aid, "finding_id": finding_id},
            ).json()
        rid_fail = r_fail["id"]
        client.post(f"/api/v1/repairs/{rid_fail}/approve")

        # Symlink protection during apply -> 403
        target_path = ws / "edge-proj" / "app.py"
        real_lstat = __import__("os").lstat

        def fake_lstat(path_arg, *args, **kwargs):
            if str(path_arg).lower() == str(target_path).lower():
                return SimpleNamespace(st_mode=stat.S_IFLNK | 0o777, st_file_attributes=0)
            return real_lstat(path_arg, *args, **kwargs)

        with patch("app.services.path_security.os.lstat", side_effect=fake_lstat):
            sym_apply = client.post(
                f"/api/v1/repairs/{rid_fail}/apply",
                json={"expected_original_sha256": orig_sha},
            )
        assert sym_apply.status_code == 403

        # DB failure during apply restores original content on disk
        with patch(
            "app.services.repair_service._commit_or_raise",
            side_effect=AppException("DB fail", code="DATABASE_ERROR", status_code=500),
        ):
            db_fail = client.post(
                f"/api/v1/repairs/{rid_fail}/apply",
                json={"expected_original_sha256": orig_sha},
            )
        assert db_fail.status_code == 500
        assert client.get(f"/api/v1/projects/{pid}/files/{fid}/content").json()["content"] == orig_code

        # Successful apply -> verify -> failed
        applied = client.post(
            f"/api/v1/repairs/{rid_fail}/apply",
            json={"expected_original_sha256": orig_sha},
        ).json()
        ver_fail = client.post(f"/api/v1/repairs/{rid_fail}/verify").json()
        assert ver_fail["verification_status"] == "failed"
        assert ver_fail["target_finding_resolved"] is False

        # Concurrent user edit after apply -> rollback rejected (409 STALE_FILE_CONFLICT)
        client.put(
            f"/api/v1/projects/{pid}/files/{fid}/content",
            json={"content": "def f():\n    return []\n", "expected_sha256": applied["proposed_sha256"]},
        )
        rb_conflict = client.post(
            f"/api/v1/repairs/{rid_fail}/rollback",
            json={"expected_current_sha256": applied["proposed_sha256"]},
        )
        assert rb_conflict.status_code == 409
        assert rb_conflict.json()["error"]["code"] == "STALE_FILE_CONFLICT"

        # 3. Verification inconclusive when repaired non-syntax file introduces a syntax error
        pid3, fid3, aid3, finding3, sha3 = _setup_project_and_finding(
            client, ws, name="inc-proj", content=orig_code
        )
        with patch.object(
            GeminiRepairService,
            "_call_gemini_sync",
            return_value=json.dumps(
                {"summary": "Broken syntax", "explanation": "Oops", "proposed_content": syntax_err_code}
            ),
        ):
            r_inc = client.post(
                "/api/v1/repairs/generate",
                json={"project_id": pid3, "file_id": fid3, "analysis_id": aid3, "finding_id": finding3},
            ).json()
        client.post(f"/api/v1/repairs/{r_inc['id']}/approve")
        client.post(
            f"/api/v1/repairs/{r_inc['id']}/apply",
            json={"expected_original_sha256": sha3},
        )
        ver_inc = client.post(f"/api/v1/repairs/{r_inc['id']}/verify").json()
        assert ver_inc["verification_status"] == "inconclusive"

        # Repair filtering works
        filtered = client.get(f"/api/v1/repairs?project_id={pid}&approval_status=rejected").json()
        assert len(filtered) == 1
        assert filtered[0]["id"] == r_rej["id"]
