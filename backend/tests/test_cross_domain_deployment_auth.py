"""Cross-domain Vercel+Render auth, cookie, CSRF, CORS, and full E2E acceptance tests."""

import json
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings
from app.db.session import build_sqlite_url
from app.main import create_app
from app.services.gemini_repair_service import GeminiRepairService

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _migrated_prod_settings(tmp_path: Path, cors_origins: list[str] | None = None) -> Settings:
    db_file = tmp_path / "prod_deploy.db"
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", build_sqlite_url(str(db_file)))
    command.upgrade(cfg, "head")

    ws = tmp_path / "workspaces"
    ws.mkdir(parents=True, exist_ok=True)
    return Settings(
        app_env="production",
        debug=False,
        database_url=build_sqlite_url(str(db_file)),
        gemini_api_key="AIzaFakeProdDeployKey1234567890",
        gemini_model="gemini-2.5-flash",
        cors_origins=cors_origins if cors_origins is not None else ["https://fixmate.vercel.app"],
        allowed_workspace_roots=[str(ws)],
        jwt_secret_key="prod-test-jwt-secret-32-bytes-minimum-key",
        admin_email="admin@fixmate.local",
        admin_password="ProdAdminPassword123!",
        auth_rate_limit_max_attempts=30,
        auth_rate_limit_window_seconds=60,
    )


def test_production_rejects_wildcard_cors_and_disables_swagger_docs(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        create_app(_migrated_prod_settings(tmp_path, cors_origins=["*"]))

    app = create_app(_migrated_prod_settings(tmp_path))
    with TestClient(app) as client:
        assert client.get("/api/v1/docs").status_code == 404
        assert client.get("/api/v1/redoc").status_code == 404
        assert client.get("/api/v1/openapi.json").status_code == 404
        health = client.get("/api/v1/health")
        assert health.status_code == 200
        assert health.json()["status"] == "healthy"


def test_cross_origin_cookies_csrf_cors_and_e2e_lifecycle(tmp_path: Path) -> None:
    app = create_app(_migrated_prod_settings(tmp_path))
    vercel_origin = "https://fixmate.vercel.app"

    with TestClient(app, base_url="https://api.fixmate.onrender.com") as client:
        # Preflight OPTIONS for allowed Vercel origin
        preflight = client.options(
            "/api/v1/projects",
            headers={
                "Origin": vercel_origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type, X-CSRF-Token",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == vercel_origin
        assert preflight.headers.get("access-control-allow-credentials") == "true"

        # Disallowed origin does not receive ACAO
        bad_origin = client.options(
            "/api/v1/projects",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert bad_origin.headers.get("access-control-allow-origin") != "https://evil.example.com"

        # Register & Login
        reg = client.post(
            "/api/v1/auth/register",
            headers={"Origin": vercel_origin},
            json={
                "full_name": "Vercel User",
                "email": "vercel.user@example.com",
                "password": "UserPass123!",
                "confirm_password": "UserPass123!",
            },
        )
        assert reg.status_code == 201

        login = client.post(
            "/api/v1/auth/login",
            headers={"Origin": vercel_origin},
            json={"email": "vercel.user@example.com", "password": "UserPass123!"},
        )
        assert login.status_code == 200
        assert login.headers.get("access-control-allow-origin") == vercel_origin
        assert "x-csrf-token" in {k.lower() for k in login.headers.keys()}
        assert "x-csrf-token" in (login.headers.get("access-control-expose-headers") or "").lower()

        set_cookies = login.headers.get_list("set-cookie")
        access_cookie = next(c for c in set_cookies if "fixmate_access_token=" in c)
        csrf_cookie = next(c for c in set_cookies if "fixmate_csrf_token=" in c)
        assert "HttpOnly" in access_cookie
        assert "Secure" in access_cookie
        assert "samesite=none" in access_cookie.lower()
        assert "Secure" in csrf_cookie
        assert "samesite=none" in csrf_cookie.lower()

        csrf_token = login.json()["csrf_token"]
        assert csrf_token and csrf_token == login.headers.get("X-CSRF-Token")

        # /auth/me restores session and echoes X-CSRF-Token header
        me = client.get("/api/v1/auth/me", headers={"Origin": vercel_origin})
        assert me.status_code == 200
        assert me.headers.get("X-CSRF-Token") == csrf_token

        # Mutation without X-CSRF-Token fails with 403 CSRF_VALIDATION_FAILED
        no_csrf = client.post(
            "/api/v1/projects",
            headers={"Origin": vercel_origin},
            json={"name": "BlockedProj", "language": "Python"},
        )
        assert no_csrf.status_code == 403
        assert no_csrf.json()["error"]["code"] == "CSRF_VALIDATION_FAILED"

        # Mutation with invalid X-CSRF-Token fails with 403 CSRF_VALIDATION_FAILED
        bad_csrf = client.post(
            "/api/v1/projects",
            headers={"Origin": vercel_origin, "X-CSRF-Token": "wrong-token"},
            json={"name": "BlockedProj", "language": "Python"},
        )
        assert bad_csrf.status_code == 403
        assert bad_csrf.json()["error"]["code"] == "CSRF_VALIDATION_FAILED"

        # Valid CSRF header permits full E2E workflow
        headers = {"Origin": vercel_origin, "X-CSRF-Token": csrf_token}
        proj = client.post(
            "/api/v1/projects",
            headers=headers,
            json={"name": "DeployE2E", "language": "Python"},
        )
        assert proj.status_code == 201
        pid = proj.json()["id"]

        f_resp = client.post(
            f"/api/v1/projects/{pid}/files/create",
            headers=headers,
            json={"relative_path": "app.py", "content": "def f(x):\n    return eval(x)\n"},
        )
        assert f_resp.status_code == 201
        fid = f_resp.json()["id"]
        orig_sha = f_resp.json()["sha256_hash"]

        ana = client.post(f"/api/v1/projects/{pid}/analyze", headers=headers, json={"use_gemini": False})
        assert ana.status_code == 201
        aid = ana.json()["id"]

        dash_before = client.get("/api/v1/users/me/dashboard", headers=headers).json()
        assert dash_before["active_bugs"] == 1
        assert dash_before["severity_counts"]["critical"] == 1

        finding_id = client.get(f"/api/v1/analyses/{aid}/findings", headers=headers).json()[0]["id"]
        with patch.object(
            GeminiRepairService,
            "_call_gemini_sync",
            return_value=json.dumps({
                "summary": "Use ast.literal_eval",
                "explanation": "Safe parse",
                "expected_impact": "Safe",
                "potential_risks": "Low",
                "verification_recommendations": "Re-scan",
                "proposed_content": "import ast\n\n\ndef f(x):\n    return ast.literal_eval(x)\n",
            }),
        ):
            rep = client.post(
                "/api/v1/repairs/generate",
                headers=headers,
                json={"project_id": pid, "file_id": fid, "analysis_id": aid, "finding_id": finding_id},
            )
            assert rep.status_code == 201
            rid = rep.json()["id"]

        assert client.get(f"/api/v1/repairs/{rid}/preview", headers=headers).status_code == 200
        assert client.post(f"/api/v1/repairs/{rid}/approve", headers=headers, json={}).status_code == 200
        applied = client.post(
            f"/api/v1/repairs/{rid}/apply",
            headers=headers,
            json={"expected_original_sha256": orig_sha},
        )
        assert applied.status_code == 200
        new_sha = applied.json()["proposed_sha256"]

        verified = client.post(f"/api/v1/repairs/{rid}/verify", headers=headers)
        assert verified.status_code == 200
        assert verified.json()["target_finding_resolved"] is True

        dash_after = client.get("/api/v1/users/me/dashboard", headers=headers).json()
        assert dash_after["active_bugs"] == 0
        assert dash_after["resolved_bugs"] == 1
        assert dash_after["severity_counts"]["critical"] == 0

        rb = client.post(
            f"/api/v1/repairs/{rid}/rollback",
            headers=headers,
            json={"expected_current_sha256": new_sha},
        )
        assert rb.status_code == 200
        assert client.get(f"/api/v1/projects/{pid}/findings", headers=headers).json()[0]["status"] == "reopened"

        # Logout clears cookies & revokes session
        logout = client.post("/api/v1/auth/logout", headers=headers)
        assert logout.status_code == 204
        assert client.get("/api/v1/auth/me", headers={"Origin": vercel_origin}).status_code == 401
        assert client.get("/api/v1/projects", headers={"Origin": vercel_origin}).status_code == 401
