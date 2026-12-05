"""Shared pytest fixtures for FIXMATE AI backend tests."""

from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.auth_service import auth_rate_limiter

TEST_ADMIN_EMAIL = "admin@fixmate.local"
TEST_ADMIN_PASSWORD = "TestAdminPassword123!"
TEST_JWT_SECRET = "test-jwt-secret-key-for-pytest-only-32bytes"


def login_test_client(
    test_client: TestClient,
    email: str = TEST_ADMIN_EMAIL,
    password: str = TEST_ADMIN_PASSWORD,
) -> TestClient:
    """Authenticate a TestClient and attach its CSRF header for cookie mutations."""
    resp = test_client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert resp.status_code == 200, resp.text
    csrf = test_client.cookies.get("fixmate_csrf_token", "")
    if csrf:
        test_client.headers["X-CSRF-Token"] = csrf
    return test_client


@pytest.fixture(autouse=True)
def _reset_auth_rate_limiter() -> None:
    auth_rate_limiter.reset()


@pytest.fixture
def workspace_dir(tmp_path: Path) -> Path:
    ws = tmp_path / "workspaces"
    ws.mkdir(parents=True, exist_ok=True)
    return ws


@pytest.fixture
def temp_db_url(tmp_path: Path) -> str:
    db_file = tmp_path / "test_fixmate.db"
    return f"sqlite:///{db_file.as_posix()}"


@pytest.fixture
def unconfigured_settings(temp_db_url: str, workspace_dir: Path) -> Settings:
    return Settings(
        app_env="test",
        database_url=temp_db_url,
        gemini_api_key="",
        gemini_model="gemini-2.5-flash",
        cors_origins=["http://localhost:5173"],
        allowed_workspace_roots=[str(workspace_dir)],
        jwt_secret_key=TEST_JWT_SECRET,
        admin_email=TEST_ADMIN_EMAIL,
        admin_password=TEST_ADMIN_PASSWORD,
    )


@pytest.fixture
def configured_settings(temp_db_url: str, workspace_dir: Path) -> Settings:
    return Settings(
        app_env="test",
        database_url=temp_db_url,
        gemini_api_key="AIzaFakeTestKeyValue1234567890",
        gemini_model="gemini-2.5-flash",
        cors_origins=["http://localhost:5173"],
        allowed_workspace_roots=[str(workspace_dir)],
        jwt_secret_key=TEST_JWT_SECRET,
        admin_email=TEST_ADMIN_EMAIL,
        admin_password=TEST_ADMIN_PASSWORD,
    )


@pytest.fixture
def client(unconfigured_settings: Settings) -> TestClient:
    app = create_app(unconfigured_settings)
    with TestClient(app) as test_client:
        yield login_test_client(test_client)
