"""Comprehensive authentication, single-admin constraint, RBAC, and strict user data isolation tests."""

from datetime import timedelta
import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.main import create_app
from app.models.user import User
from app.services.auth_service import create_access_token, hash_password
from app.services.gemini_repair_service import GeminiRepairService
from tests.conftest import TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD, TEST_JWT_SECRET, login_test_client


def _build_settings(tmp_path: Path) -> Settings:
    ws = tmp_path.resolve() / "ws"
    ws.mkdir(parents=True, exist_ok=True)
    return Settings(
        app_env="test",
        database_url=f"sqlite:///{(tmp_path.resolve() / 'auth_test.db').as_posix()}",
        gemini_api_key="AIzaFakeAuthTestKey1234567890",
        gemini_model="gemini-2.5-flash",
        allowed_workspace_roots=[str(ws)],
        jwt_secret_key=TEST_JWT_SECRET,
        admin_email=TEST_ADMIN_EMAIL,
        admin_password=TEST_ADMIN_PASSWORD,
        auth_rate_limit_max_attempts=5,
        auth_rate_limit_window_seconds=60,
    )


def test_single_admin_constraint_and_public_escalation_blocked(tmp_path: Path) -> None:
    settings = _build_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        # Public registration with role='admin' must be rejected (403)
        esc = client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Evil User",
                "email": "evil@example.com",
                "password": "Password123",
                "confirm_password": "Password123",
                "role": "admin",
            },
        )
        assert esc.status_code == 403

        # Regular registration succeeds and creates role='user'
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Alice Dev",
                "email": "alice@example.com",
                "password": "Password123",
                "confirm_password": "Password123",
            },
        )
        assert reg.status_code == 201
        assert reg.json()["role"] == "user"
        assert "password_hash" not in reg.json()

        # Duplicate email rejected (409)
        dup = client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Alice Copy",
                "email": "alice@example.com",
                "password": "Password123",
                "confirm_password": "Password123",
            },
        )
        assert dup.status_code == 409

        # Direct DB attempt to insert a second admin fails via partial unique index
        with app.state.session_factory() as db:
            db.add(
                User(
                    full_name="Second Admin",
                    email="admin2@example.com",
                    password_hash=hash_password("Password123"),
                    role="admin",
                )
            )
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()


def test_auth_tokens_expiration_logout_disabled_and_rate_limit(tmp_path: Path) -> None:
    settings = _build_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Bob User",
                "email": "bob@example.com",
                "password": "Password123",
                "confirm_password": "Password123",
            },
        )

        # Unauthenticated request rejected (401)
        assert client.get("/api/v1/projects").status_code == 401
        assert client.get("/api/v1/auth/me").status_code == 401

        # Invalid token rejected (401)
        assert (
            client.get(
                "/api/v1/auth/me", headers={"Authorization": "Bearer invalid.jwt.token"}
            ).status_code
            == 401
        )

        # Expired token rejected (401)
        with app.state.session_factory() as db:
            from sqlalchemy import select

            bob = db.scalar(select(User).where(User.email == "bob@example.com"))
            assert bob is not None
            expired_tok, _ = create_access_token(
                bob, settings, expires_delta=timedelta(seconds=-10)
            )
        assert (
            client.get(
                "/api/v1/auth/me", headers={"Authorization": f"Bearer {expired_tok}"}
            ).status_code
            == 401
        )

        # Login succeeds & sets HttpOnly cookie
        login_test_client(client, "bob@example.com", "Password123")
        me = client.get("/api/v1/auth/me")
        assert me.status_code == 200
        assert me.json()["role"] == "user"

        # Logout invalidates session server-side
        saved_cookie = client.cookies.get(settings.auth_cookie_name)
        assert client.post("/api/v1/auth/logout").status_code == 204
        assert client.get("/api/v1/auth/me").status_code == 401
        # Replaying old cookie token after logout must fail (token_version incremented)
        assert (
            client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {saved_cookie}"},
            ).status_code
            == 401
        )

        # Admin disables Bob -> Bob cannot log in (403)
        admin_client = TestClient(app)
        login_test_client(admin_client, TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD)
        users = admin_client.get("/api/v1/admin/users").json()
        bob_row = next(u for u in users if u["email"] == "bob@example.com")
        assert admin_client.patch(
            f"/api/v1/admin/users/{bob_row['id']}/status", json={"is_active": False}
        ).status_code == 200

        # Admin cannot deactivate themselves (403)
        admin_row = next(u for u in users if u["role"] == "admin")
        assert (
            admin_client.patch(
                f"/api/v1/admin/users/{admin_row['id']}/status", json={"is_active": False}
            ).status_code
            == 403
        )

        disabled_login = client.post(
            "/api/v1/auth/login",
            json={"email": "bob@example.com", "password": "Password123"},
        )
        assert disabled_login.status_code == 403

        # Invalid password & rate limiting (429 after 5 attempts total for admin email)
        for _ in range(4):
            r = client.post(
                "/api/v1/auth/login",
                json={"email": TEST_ADMIN_EMAIL, "password": "WrongPassword!"},
            )
            assert r.status_code == 401
        limited = client.post(
            "/api/v1/auth/login",
            json={"email": TEST_ADMIN_EMAIL, "password": "WrongPassword!"},
        )
        assert limited.status_code == 429


def test_strict_user_data_isolation_and_admin_only_gemini_diagnostics(tmp_path: Path) -> None:
    settings = _build_settings(tmp_path)
    app = create_app(settings)

    client_a = TestClient(app)
    client_b = TestClient(app)
    admin_client = TestClient(app)

    with client_a, client_b, admin_client:
        client_a.post(
            "/api/v1/auth/register",
            json={
                "full_name": "User A",
                "email": "usera@example.com",
                "password": "Password123",
                "confirm_password": "Password123",
            },
        )
        client_b.post(
            "/api/v1/auth/register",
            json={
                "full_name": "User B",
                "email": "userb@example.com",
                "password": "Password123",
                "confirm_password": "Password123",
            },
        )
        login_test_client(client_a, "usera@example.com", "Password123")
        login_test_client(client_b, "userb@example.com", "Password123")
        login_test_client(admin_client, TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD)

        # Regular user CANNOT access admin endpoints or Gemini diagnostics (403)
        assert client_a.post("/api/v1/system/ai-test").status_code == 403
        assert client_a.get("/api/v1/system/ai-status").status_code == 403
        assert client_a.get("/api/v1/system/info").status_code == 403
        assert client_a.get("/api/v1/system/overview").status_code == 403
        assert client_a.get("/api/v1/admin/users").status_code == 403

        # Admin CAN access admin endpoints
        assert admin_client.get("/api/v1/system/overview").status_code == 200
        assert admin_client.get("/api/v1/admin/users").status_code == 200

        # User B creates project, file, analysis, and repair
        proj_b = client_b.post("/api/v1/projects", json={"name": "UserB-Proj"}).json()
        pid_b = proj_b["id"]
        file_b = client_b.post(
            f"/api/v1/projects/{pid_b}/files/create",
            json={"relative_path": "bug.py", "content": "def f(x):\n    return eval(x)\n"},
        ).json()
        ana_b = client_b.post(
            f"/api/v1/projects/{pid_b}/analyze", json={"use_gemini": False}
        ).json()
        aid_b = ana_b["id"]
        findings_b = client_b.get(f"/api/v1/analyses/{aid_b}/findings").json()
        fid_b = findings_b[0]["id"]

        payload = json.dumps({
            "summary": "Replace eval",
            "explanation": "Safe parse",
            "expected_impact": "Safe",
            "potential_risks": "None",
            "verification_recommendations": "Re-run",
            "proposed_content": "import ast\ndef f(x):\n    return ast.literal_eval(x)\n",
        })
        with patch.object(GeminiRepairService, "_call_gemini_sync", return_value=payload):
            rep_b = client_b.post(
                "/api/v1/repairs/generate",
                json={
                    "project_id": pid_b,
                    "file_id": file_b["id"],
                    "analysis_id": aid_b,
                    "finding_id": fid_b,
                    "expected_sha256": file_b["sha256_hash"],
                },
            ).json()
        rid_b = rep_b["id"]

        # User A lists are empty / isolated
        assert client_a.get("/api/v1/projects").json() == []
        assert client_a.get("/api/v1/analyses").json() == []
        assert client_a.get("/api/v1/repairs").json() == []
        assert client_a.get("/api/v1/users/me/dashboard").json()["total_projects"] == 0

        # Direct API access by User A to User B's resources MUST return 403
        assert client_a.get(f"/api/v1/projects/{pid_b}").status_code == 403
        assert client_a.patch(f"/api/v1/projects/{pid_b}", json={"name": "hacked"}).status_code == 403
        assert client_a.delete(f"/api/v1/projects/{pid_b}").status_code == 403
        assert client_a.get(f"/api/v1/projects/{pid_b}/files").status_code == 403
        assert client_a.get(f"/api/v1/projects/{pid_b}/files/{file_b['id']}/content").status_code == 403
        assert client_a.get(f"/api/v1/analyses/{aid_b}").status_code == 403
        assert client_a.get(f"/api/v1/analyses/{aid_b}/findings").status_code == 403
        assert client_a.patch(f"/api/v1/findings/{fid_b}", json={"status": "dismissed"}).status_code == 403
        assert client_a.get(f"/api/v1/repairs/{rid_b}").status_code == 403
        assert client_a.get(f"/api/v1/repairs/{rid_b}/preview").status_code == 403
        assert client_a.post(f"/api/v1/repairs/{rid_b}/approve").status_code == 403
        assert client_a.get(f"/api/v1/repairs/{rid_b}/history").status_code == 403


def test_admin_password_reset_cli_rejects_old_and_allows_new_login(tmp_path: Path) -> None:
    from app.cli.reset_admin_password import run_reset_admin_password

    settings = _build_settings(tmp_path)
    app = create_app(settings)
    new_password = "NewAdminPass123"

    with TestClient(app) as admin_client, TestClient(app) as user_client, TestClient(app) as fresh_client:
        # Register a regular user to verify non-admin accounts remain untouched
        reg = user_client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Regular User",
                "email": "regular@example.com",
                "password": "UserPass123",
                "confirm_password": "UserPass123",
            },
        )
        assert reg.status_code == 201

        # Admin logs in with initial password and records identity
        login_test_client(admin_client, TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD)
        me_before = admin_client.get("/api/v1/auth/me")
        assert me_before.status_code == 200
        before_data = me_before.json()
        assert before_data["email"] == TEST_ADMIN_EMAIL
        assert before_data["role"] == "admin"

        # Weak password rejected
        with patch("app.cli.reset_admin_password.getpass.getpass", side_effect=["weak", "weak"]):
            assert run_reset_admin_password(settings=settings) == 1

        # Mismatched confirmation rejected
        with patch(
            "app.cli.reset_admin_password.getpass.getpass",
            side_effect=[new_password, "DifferentPass123"],
        ):
            assert run_reset_admin_password(settings=settings) == 1

        # Valid reset succeeds
        with patch(
            "app.cli.reset_admin_password.getpass.getpass",
            side_effect=[new_password, new_password],
        ):
            assert run_reset_admin_password(settings=settings) == 0

        # Existing admin session token is invalidated by token_version bump
        assert admin_client.get("/api/v1/auth/me").status_code == 401

        # Old password is rejected
        old_login = fresh_client.post(
            "/api/v1/auth/login",
            json={"email": TEST_ADMIN_EMAIL, "password": TEST_ADMIN_PASSWORD},
        )
        assert old_login.status_code == 401

        # New password succeeds and preserves admin id, email, and role
        new_login = fresh_client.post(
            "/api/v1/auth/login",
            json={"email": TEST_ADMIN_EMAIL, "password": new_password},
        )
        assert new_login.status_code == 200
        me_after = fresh_client.get("/api/v1/auth/me")
        assert me_after.status_code == 200
        after_data = me_after.json()
        assert after_data["id"] == before_data["id"]
        assert after_data["email"] == TEST_ADMIN_EMAIL
        assert after_data["role"] == "admin"

        # Regular user remains unaffected and can still authenticate
        user_login = fresh_client.post(
            "/api/v1/auth/login",
            json={"email": "regular@example.com", "password": "UserPass123"},
        )
        assert user_login.status_code == 200
        assert user_login.json()["user"]["role"] == "user"


def test_user_dashboard_with_populated_analyses_findings_repairs_and_isolation(
    tmp_path: Path,
) -> None:
    """Regression test for CodeAnalysisRead NameError on /users/me/dashboard with real project data."""
    settings = _build_settings(tmp_path)
    app = create_app(settings)

    with (
        TestClient(app) as client_a,
        TestClient(app) as client_b,
        TestClient(app) as client_c,
        TestClient(app) as admin_client,
    ):
        for client, name, email in (
            (client_a, "Alice User", "alice.dash@example.com"),
            (client_b, "Bob User", "bob.dash@example.com"),
            (client_c, "Empty User", "empty.dash@example.com"),
        ):
            reg = client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": name,
                    "email": email,
                    "password": "UserPass123",
                    "confirm_password": "UserPass123",
                },
            )
            assert reg.status_code == 201
            login_test_client(client, email, "UserPass123")

        # Empty user gets 200 with zero counts
        empty_dash = client_c.get("/api/v1/users/me/dashboard")
        assert empty_dash.status_code == 200
        assert empty_dash.json()["total_projects"] == 0
        assert empty_dash.json()["recent_analyses"] == []

        # User A creates project, file, analysis, finding, and repair
        proj_a = client_a.post(
            "/api/v1/projects",
            json={"name": "Alice Service", "language": "Python"},
        )
        assert proj_a.status_code == 201
        pid_a = proj_a.json()["id"]
        assert (
            client_a.post(
                f"/api/v1/projects/{pid_a}/files/create",
                json={
                    "relative_path": "app.py",
                    "content": "import subprocess\nsubprocess.run('ls', shell=True)\n",
                },
            ).status_code
            == 201
        )
        ana_a = client_a.post(f"/api/v1/projects/{pid_a}/analyze", json={"use_gemini": False})
        assert ana_a.status_code == 201
        aid_a = ana_a.json()["id"]
        findings_a = client_a.get(f"/api/v1/analyses/{aid_a}/findings").json()
        assert len(findings_a) >= 1
        fid_a = findings_a[0]["id"]
        file_id_a = findings_a[0]["project_file_id"]

        with patch.object(
            GeminiRepairService,
            "_call_gemini_sync",
            return_value=json.dumps({
                "summary": "Avoid shell=True",
                "explanation": "Pass argument list",
                "expected_impact": "Eliminates shell injection",
                "potential_risks": "Low",
                "verification_recommendations": "Re-scan",
                "proposed_content": "import subprocess\nsubprocess.run(['ls'], shell=False)\n",
            }),
        ):
            rep_a = client_a.post(
                "/api/v1/repairs/generate",
                json={
                    "project_id": pid_a,
                    "file_id": file_id_a,
                    "analysis_id": aid_a,
                    "finding_id": fid_a,
                },
            )
            assert rep_a.status_code == 201

        # User B creates their own project and analysis
        proj_b = client_b.post(
            "/api/v1/projects",
            json={"name": "Bob Private App", "language": "Python"},
        )
        assert proj_b.status_code == 201
        pid_b = proj_b.json()["id"]
        assert (
            client_b.post(
                f"/api/v1/projects/{pid_b}/files/create",
                json={"relative_path": "main.py", "content": "x = 1\nprint(x)\n"},
            ).status_code
            == 201
        )
        assert client_b.post(f"/api/v1/projects/{pid_b}/analyze", json={"use_gemini": False}).status_code == 201

        # User A dashboard returns 200 with populated recent_analyses and strict isolation
        dash_a_res = client_a.get("/api/v1/users/me/dashboard")
        assert dash_a_res.status_code == 200
        dash_a = dash_a_res.json()
        assert dash_a["user"]["email"] == "alice.dash@example.com"
        assert dash_a["total_projects"] == 1
        assert dash_a["total_analyses"] == 1
        assert dash_a["total_detected_issues"] == len(findings_a)
        assert dash_a["total_repairs"] == 1
        assert dash_a["pending_approvals"] == 1
        assert len(dash_a["recent_analyses"]) == 1
        assert dash_a["recent_analyses"][0]["id"] == aid_a
        assert [p["name"] for p in dash_a["projects"]] == ["Alice Service"]
        assert all(r["project_id"] == pid_a for r in dash_a["recent_repairs"])

        # User B dashboard returns 200 and never sees Alice's data
        dash_b_res = client_b.get("/api/v1/users/me/dashboard")
        assert dash_b_res.status_code == 200
        dash_b = dash_b_res.json()
        assert dash_b["user"]["email"] == "bob.dash@example.com"
        assert dash_b["total_projects"] == 1
        assert dash_b["total_analyses"] == 1
        assert dash_b["total_repairs"] == 0
        assert [p["name"] for p in dash_b["projects"]] == ["Bob Private App"]
        assert dash_b["recent_repairs"] == []

        # Regular users remain blocked from admin endpoints
        assert client_a.get("/api/v1/system/overview").status_code == 403
        assert client_a.get("/api/v1/system/ai-status").status_code == 403
        assert client_a.get("/api/v1/admin/users").status_code == 403

        # Admin endpoints continue working normally
        login_test_client(admin_client, TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD)
        assert admin_client.get("/api/v1/system/overview").status_code == 200
        assert admin_client.get("/api/v1/system/ai-status").status_code == 200
        assert admin_client.get("/api/v1/admin/users").status_code == 200
