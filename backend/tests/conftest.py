"""Shared pytest fixtures for FIXMATE AI backend tests."""

from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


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
    )


@pytest.fixture
def client(unconfigured_settings: Settings) -> TestClient:
    app = create_app(unconfigured_settings)
    with TestClient(app) as test_client:
        yield test_client
