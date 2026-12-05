"""End-to-end backend tests for the persistent BugFinding resolution lifecycle."""

import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.gemini_repair_service import GeminiRepairService
from tests.conftest import TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD, TEST_JWT_SECRET, login_test_client


def _build_settings(tmp_path: Path) -> Settings:
    ws = tmp_path.resolve() / "ws"
    ws.mkdir(parents=True, exist_ok=True)
    return Settings(
        app_env="test",
        database_url=f"sqlite:///{(tmp_path.resolve() / 'lifecycle.db').as_posix()}",
        gemini_api_key="AIzaFakeLifecycleKey1234567890",
        gemini_model="gemini-2.5-flash",
        allowed_workspace_roots=[str(ws)],
        jwt_secret_key=TEST_JWT_SECRET,
        admin_email=TEST_ADMIN_EMAIL,
        admin_password=TEST_ADMIN_PASSWORD,
        auth_rate_limit_max_attempts=20,
        auth_rate_limit_window_seconds=60,
    )


def test_full_finding_lifecycle_verify_rollback_and_rescan_reconciliation(tmp_path: Path) -> None:
    settings = _build_settings(tmp_path)
    app = create_app(settings)

    with TestClient(app) as client_a, TestClient(app) as client_b, TestClient(app) as admin:
        # Register & login User A and User B
        for client, name, email in (
            (client_a, "Alice Lifecycle", "alice.life@example.com"),
            (client_b, "Bob Lifecycle", "bob.life@example.com"),
        ):
            assert (
                client.post(
                    "/api/v1/auth/register",
                    json={
                        "full_name": name,
                        "email": email,
                        "password": "UserPass123",
                        "confirm_password": "UserPass123",
                    },
                ).status_code
                == 201
            )
            login_test_client(client, email, "UserPass123")

        # 1. Create project + vulnerable Python file -> scan -> finding starts as 'open'
        proj = client_a.post(
            "/api/v1/projects",
            json={"name": "Lifecycle App", "language": "Python"},
        )
        assert proj.status_code == 201
        pid = proj.json()["id"]

        file_resp = client_a.post(
            f"/api/v1/projects/{pid}/files/create",
            json={
                "relative_path": "vuln.py",
                "content": "def run_user_expr(expr):\n    return eval(expr)\n",
            },
        )
        assert file_resp.status_code == 201
        file_id = file_resp.json()["id"]
        orig_sha = file_resp.json()["sha256_hash"]

        ana1 = client_a.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False})
        assert ana1.status_code == 201
        aid1 = ana1.json()["id"]

        findings1 = client_a.get(f"/api/v1/analyses/{aid1}/findings").json()
        assert len(findings1) == 1
        finding = findings1[0]
        fid = finding["id"]
        assert finding["status"] == "open"

        # User B cannot update User A's finding
        assert (
            client_b.patch(f"/api/v1/findings/{fid}", json={"status": "dismissed"}).status_code
            == 403
        )

        # Dashboard shows 1 active bug, 0 resolved
        dash1 = client_a.get("/api/v1/users/me/dashboard").json()
        assert dash1["active_bugs"] == 1
        assert dash1["resolved_bugs"] == 0
        assert sum(dash1["severity_counts"].values()) == 1

        # 2. Generate repair -> finding stays 'open'
        bad_patch = json.dumps({
            "summary": "Still uses eval",
            "explanation": "Incomplete fix",
            "expected_impact": "None",
            "potential_risks": "Still vulnerable",
            "verification_recommendations": "Re-scan",
            "proposed_content": "def run_user_expr(expr):\n    return eval(str(expr))\n",
        })
        with patch.object(GeminiRepairService, "_call_gemini_sync", return_value=bad_patch):
            bad_rep = client_a.post(
                "/api/v1/repairs/generate",
                json={
                    "project_id": pid,
                    "file_id": file_id,
                    "analysis_id": aid1,
                    "finding_id": fid,
                },
            )
            assert bad_rep.status_code == 201
            bad_rid = bad_rep.json()["id"]

        assert client_a.get(f"/api/v1/projects/{pid}/findings").json()[0]["status"] == "open"

        # 3. Approve repair -> finding stays 'open'
        assert client_a.post(f"/api/v1/repairs/{bad_rid}/approve", json={}).status_code == 200
        assert client_a.get(f"/api/v1/projects/{pid}/findings").json()[0]["status"] == "open"

        # 4. Apply repair -> finding becomes 'in_progress'
        applied_bad = client_a.post(
            f"/api/v1/repairs/{bad_rid}/apply",
            json={"expected_original_sha256": orig_sha},
        )
        assert applied_bad.status_code == 200
        bad_new_sha = applied_bad.json()["proposed_sha256"]
        assert client_a.get(f"/api/v1/projects/{pid}/findings").json()[0]["status"] == "in_progress"

        # 5. Failed verification -> finding must NOT become 'resolved'
        verify_bad = client_a.post(f"/api/v1/repairs/{bad_rid}/verify")
        assert verify_bad.status_code == 200
        assert verify_bad.json()["verification_status"] == "failed"
        assert verify_bad.json()["target_finding_resolved"] is False
        assert client_a.get(f"/api/v1/projects/{pid}/findings").json()[0]["status"] == "in_progress"

        # Roll back the failed repair -> finding returns to 'open'
        rb_bad = client_a.post(
            f"/api/v1/repairs/{bad_rid}/rollback",
            json={"expected_current_sha256": bad_new_sha},
        )
        assert rb_bad.status_code == 200
        assert client_a.get(f"/api/v1/projects/{pid}/findings").json()[0]["status"] == "open"

        # 6. Generate, approve, apply, and verify a GOOD repair -> finding becomes 'resolved'
        good_patch = json.dumps({
            "summary": "Use ast.literal_eval",
            "explanation": "Safe literal parsing",
            "expected_impact": "Eliminates arbitrary code execution",
            "potential_risks": "None",
            "verification_recommendations": "Re-scan",
            "proposed_content": "import ast\n\n\ndef run_user_expr(expr):\n    return ast.literal_eval(expr)\n",
        })
        with patch.object(GeminiRepairService, "_call_gemini_sync", return_value=good_patch):
            good_rep = client_a.post(
                "/api/v1/repairs/generate",
                json={
                    "project_id": pid,
                    "file_id": file_id,
                    "analysis_id": aid1,
                    "finding_id": fid,
                },
            )
            assert good_rep.status_code == 201
            good_rid = good_rep.json()["id"]

        assert client_a.post(f"/api/v1/repairs/{good_rid}/approve", json={}).status_code == 200
        applied_good = client_a.post(
            f"/api/v1/repairs/{good_rid}/apply",
            json={"expected_original_sha256": orig_sha},
        )
        assert applied_good.status_code == 200
        good_new_sha = applied_good.json()["proposed_sha256"]

        verify_good = client_a.post(f"/api/v1/repairs/{good_rid}/verify")
        assert verify_good.status_code == 200
        assert verify_good.json()["verification_status"] == "passed"
        assert verify_good.json()["target_finding_resolved"] is True

        resolved_list = client_a.get(f"/api/v1/projects/{pid}/findings").json()
        assert resolved_list[0]["status"] == "resolved"
        assert resolved_list[0]["resolved_at"] is not None

        # Dashboard excludes resolved finding from active_bugs and active severity_counts
        dash2 = client_a.get("/api/v1/users/me/dashboard").json()
        assert dash2["active_bugs"] == 0
        assert dash2["resolved_bugs"] == 1
        assert dash2["total_detected_issues"] == 1
        assert sum(dash2["severity_counts"].values()) == 0

        # Admin overview reflects active_bugs=0, resolved_bugs=1
        login_test_client(admin, TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD)
        admin_ov = admin.get("/api/v1/system/overview").json()
        assert admin_ov["active_bugs"] == 0
        assert admin_ov["resolved_bugs"] == 1
        assert admin_ov["total_users"] >= 3

        # 7. Re-scan clean repaired file -> still 0 active bugs, 1 resolved
        ana2 = client_a.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False})
        assert ana2.status_code == 201
        assert ana2.json()["total_findings"] == 0
        dash3 = client_a.get("/api/v1/users/me/dashboard").json()
        assert dash3["active_bugs"] == 0
        assert dash3["resolved_bugs"] == 1

        # 8. Rollback the verified repair -> finding becomes 'reopened'
        rb_good = client_a.post(
            f"/api/v1/repairs/{good_rid}/rollback",
            json={"expected_current_sha256": good_new_sha, "notes": "Testing rollback reopen"},
        )
        assert rb_good.status_code == 200
        reopened_list = client_a.get(f"/api/v1/projects/{pid}/findings").json()
        assert reopened_list[0]["status"] == "reopened"
        assert reopened_list[0]["resolved_at"] is None

        dash4 = client_a.get("/api/v1/users/me/dashboard").json()
        assert dash4["active_bugs"] == 1
        assert dash4["resolved_bugs"] == 0
        assert dash4["reopened_bugs"] == 1
        assert sum(dash4["severity_counts"].values()) == 1
