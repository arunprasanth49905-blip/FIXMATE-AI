"""PostgreSQL URL/migration compilation and mocked Supabase Storage adapter tests."""

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

import app.models  # noqa: F401
from app.core.config import Settings
from app.core.exceptions import AppException
from app.db.base import Base
from app.db.session import build_sqlite_url
from app.main import create_app
from app.services.gemini_repair_service import GeminiRepairService
import json
from app.services.storage_service import StorageService, build_storage_object_key
from tests.conftest import TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD, TEST_JWT_SECRET, login_test_client

BACKEND_DIR = Path(__file__).resolve().parent.parent


def test_database_url_explicit_sqlite_and_postgres_validation(tmp_path: Path) -> None:
    pg_settings = Settings(
        app_env="production",
        database_url="postgres://postgres.ref:pw@db.supabase.co:6543/postgres",
        jwt_secret_key="prod-secret-key-32-bytes-minimum!",
        allowed_workspace_roots=[str(tmp_path)],
    )
    assert pg_settings.is_postgres is True
    assert pg_settings.is_sqlite is False
    assert pg_settings.resolved_database_url.startswith("postgresql+psycopg://")
    with pytest.raises(ValueError, match="only valid when DATABASE_URL uses SQLite"):
        _ = pg_settings.sqlite_path

    bad_settings = Settings(
        app_env="development",
        database_url="mysql://user:pw@localhost/db",
        allowed_workspace_roots=[str(tmp_path)],
    )
    with pytest.raises(ValueError, match="Unsupported DATABASE_URL scheme"):
        _ = bad_settings.resolved_database_url


def test_alembic_postgresql_offline_sql_generation_0001_to_0006() -> None:
    pg_dialect = postgresql.dialect()
    ddl_parts: list[str] = []
    for table in Base.metadata.sorted_tables:
        ddl_parts.append(str(CreateTable(table).compile(dialect=pg_dialect)))
        for index in table.indexes:
            ddl_parts.append(str(CreateIndex(index).compile(dialect=pg_dialect)))
    ddl = "\n".join(ddl_parts)

    assert "CREATE UNIQUE INDEX uq_users_single_admin ON users (role) WHERE role = 'admin'" in ddl
    assert "FOREIGN KEY(owner_id) REFERENCES users (id) ON DELETE CASCADE" in ddl
    assert "FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE" in ddl
    assert "FOREIGN KEY(project_file_id) REFERENCES project_files (id) ON DELETE SET NULL" in ddl
    assert "FOREIGN KEY(analysis_id) REFERENCES code_analyses (id) ON DELETE SET NULL" in ddl
    assert "datetime('now')" not in ddl


def test_storage_object_key_prevents_path_traversal() -> None:
    assert build_storage_object_key(7, 12, "src\\main.py") == "users/7/projects/12/src/main.py"
    for bad_path in ("../secret.py", "/etc/passwd", "a/../../b.py", "", "bad\x00.py"):
        with pytest.raises(AppException):
            build_storage_object_key(7, 12, bad_path)


def test_supabase_storage_adapter_operations_and_error_handling_mocked(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY"):
        StorageService(
            Settings(
                app_env="test",
                storage_backend="supabase",
                supabase_url="",
                supabase_service_role_key="",
                allowed_workspace_roots=[str(tmp_path)],
            )
        )

    store: dict[str, bytes] = {}

    class _FakeResponse:
        def __init__(self, status_code: int, content: bytes = b"", json_data=None) -> None:
            self.status_code = status_code
            self.content = content
            self._json = json_data

        def json(self):
            return self._json

    class _FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url: str, headers=None, content=None, json=None):
            if "/object/list/" in url:
                prefix = (json or {}).get("prefix", "")
                names = [{"name": k} for k in store if k.startswith(prefix)]
                return _FakeResponse(200, json_data=names)
            key = url.split("/object/fixmate-workspaces/", 1)[1]
            store[key] = content or b""
            return _FakeResponse(200)

        def get(self, url: str, headers=None):
            key = url.split("/object/fixmate-workspaces/", 1)[1]
            if key not in store:
                return _FakeResponse(404)
            return _FakeResponse(200, content=store[key])

        def delete(self, url: str, headers=None):
            key = url.split("/object/fixmate-workspaces/", 1)[1]
            store.pop(key, None)
            return _FakeResponse(200)

    settings = Settings(
        app_env="test",
        storage_backend="supabase",
        supabase_url="https://demo.supabase.co",
        supabase_service_role_key="fake-service-role-key-for-test",
        supabase_storage_bucket="fixmate-workspaces",
        max_file_size_bytes=1024,
        allowed_workspace_roots=[str(tmp_path)],
    )
    svc = StorageService(settings)

    with patch("app.services.storage_service.httpx.Client", _FakeClient):
        key = svc.upload_bytes(2, 5, "app/main.py", b"print('hi')\n")
        assert key == "users/2/projects/5/app/main.py"
        assert svc.download_bytes(2, 5, "app/main.py") == b"print('hi')\n"
        assert svc.list_project_objects(2, 5) == ["users/2/projects/5/app/main.py"]
        svc.delete_object(2, 5, "app/main.py")
        with pytest.raises(AppException) as missing_exc:
            svc.download_bytes(2, 5, "app/main.py")
        assert missing_exc.value.code == "STORAGE_OBJECT_NOT_FOUND"

    # Oversized file rejected before network call
    with pytest.raises(AppException) as size_exc:
        svc.upload_bytes(2, 5, "big.py", b"x" * 2048)
    assert size_exc.value.code == "FILE_TOO_LARGE"

    # Network unreachable maps cleanly to 503 STORAGE_UNAVAILABLE
    with patch("app.services.storage_service.httpx.Client") as mock_cli:
        mock_cli.return_value.__enter__.return_value.get.side_effect = httpx.ConnectError("down")
        with pytest.raises(AppException) as net_exc:
            svc.download_bytes(2, 5, "app/main.py")
        assert net_exc.value.code == "STORAGE_UNAVAILABLE"


def test_supabase_workspace_hydration_and_repair_sync_mocked(tmp_path: Path) -> None:
    remote_objects: dict[str, bytes] = {}

    class _FakeResp:
        def __init__(self, status_code: int, content: bytes = b"") -> None:
            self.status_code = status_code
            self.content = content

    class _FakeHttp:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url: str, headers=None, content=None, json=None):
            key = url.split("/object/fixmate-workspaces/", 1)[1]
            remote_objects[key] = content or b""
            return _FakeResp(200)

        def get(self, url: str, headers=None):
            key = url.split("/object/fixmate-workspaces/", 1)[1]
            return _FakeResp(200, remote_objects[key]) if key in remote_objects else _FakeResp(404)

        def delete(self, url: str, headers=None):
            key = url.split("/object/fixmate-workspaces/", 1)[1]
            remote_objects.pop(key, None)
            return _FakeResp(200)

    ws = tmp_path / "workspaces"
    ws.mkdir(parents=True, exist_ok=True)
    db_file = tmp_path / "supa_e2e.db"
    settings = Settings(
        app_env="test",
        database_url=build_sqlite_url(str(db_file)),
        gemini_api_key="AIzaFakeSupaTestKey1234567890",
        allowed_workspace_roots=[str(ws)],
        jwt_secret_key=TEST_JWT_SECRET,
        admin_email=TEST_ADMIN_EMAIL,
        admin_password=TEST_ADMIN_PASSWORD,
        storage_backend="supabase",
        supabase_url="https://demo.supabase.co",
        supabase_service_role_key="fake-service-role-key-for-test",
        supabase_storage_bucket="fixmate-workspaces",
    )

    with patch("app.services.storage_service.httpx.Client", _FakeHttp):
        app = create_app(settings)
        with TestClient(app) as client:
            login_test_client(client, TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD)
            proj = client.post("/api/v1/projects", json={"name": "SupaProj", "language": "Python"}).json()
            pid = proj["id"]
            fobj = client.post(
                f"/api/v1/projects/{pid}/files/create",
                json={"relative_path": "vuln.py", "content": "def f(x):\n    return eval(x)\n"},
            ).json()
            assert f"users/1/projects/{pid}/vuln.py" in remote_objects

            # Simulate ephemeral local workspace wipe before analysis & repair!
            local_file = Path(proj["root_path"]) / "vuln.py"
            local_file.unlink()
            assert not local_file.exists()

            ana = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()
            assert ana["total_findings"] == 1
            fid = client.get(f"/api/v1/analyses/{ana['id']}/findings").json()[0]["id"]

            fixed_code = "import ast\n\n\ndef f(x):\n    return ast.literal_eval(x)\n"
            with patch.object(
                GeminiRepairService,
                "_call_gemini_sync",
                return_value=json.dumps({
                    "summary": "Use literal_eval",
                    "explanation": "Safe",
                    "expected_impact": "Safe",
                    "potential_risks": "None",
                    "verification_recommendations": "Re-scan",
                    "proposed_content": fixed_code,
                }),
            ):
                rep = client.post(
                    "/api/v1/repairs/generate",
                    json={
                        "project_id": pid,
                        "file_id": fobj["id"],
                        "analysis_id": ana["id"],
                        "finding_id": fid,
                    },
                ).json()

            client.post(f"/api/v1/repairs/{rep['id']}/approve", json={})
            applied = client.post(
                f"/api/v1/repairs/{rep['id']}/apply",
                json={"expected_original_sha256": fobj["sha256_hash"]},
            ).json()
            assert remote_objects[f"users/1/projects/{pid}/vuln.py"] == fixed_code.encode("utf-8")

            # Rollback restores original code in remote storage too
            client.post(
                f"/api/v1/repairs/{rep['id']}/rollback",
                json={"expected_current_sha256": applied["proposed_sha256"]},
            )
            assert remote_objects[f"users/1/projects/{pid}/vuln.py"] == b"def f(x):\n    return eval(x)\n"
