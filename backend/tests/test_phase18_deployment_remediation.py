"""Isolated tests for Phase 18 deployment-blocker remediation (Stages B, C, D)."""

import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
import httpx
import pytest
import sqlalchemy as sa
from sqlalchemy import inspect

from app.core.config import Settings
from app.core.exceptions import AppException
from app.db.session import build_sqlite_url, create_db_engine, create_session_factory, init_db
from app.main import create_app
from app.models.project import Project
from app.models.project_file import ProjectFile
from app.models.user import User
from app.services.gemini_repair_service import GeminiRepairService
from app.services.path_security import PathSecurityService
from app.services.storage_service import StorageService
from tests.conftest import TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD, TEST_JWT_SECRET, login_test_client

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _load_migration_0006():
    path = BACKEND_DIR / "alembic" / "versions" / "0006_add_missing_foreign_keys.py"
    spec = importlib.util.spec_from_file_location("mig_0006", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def _make_supa_settings(tmp_path: Path, db_name: str = "remediation.db") -> Settings:
    ws = tmp_path / "workspaces"
    ws.mkdir(parents=True, exist_ok=True)
    return Settings(
        app_env="test",
        database_url=build_sqlite_url(str(tmp_path / db_name)),
        gemini_api_key="AIzaFakeRemediationKey1234567890",
        allowed_workspace_roots=[str(ws)],
        jwt_secret_key=TEST_JWT_SECRET,
        admin_email=TEST_ADMIN_EMAIL,
        admin_password=TEST_ADMIN_PASSWORD,
        storage_backend="supabase",
        supabase_url="https://demo.supabase.co",
        supabase_service_role_key="fake-service-role-key-for-test",
        supabase_storage_bucket="fixmate-workspaces",
    )


# ---------------------------------------------------------------------------
# Stage B: Migration 0006 SQLite + PostgreSQL dialect behavior
# ---------------------------------------------------------------------------


def test_migration_0006_sqlite_full_chain_downgrade_and_idempotency(tmp_path: Path) -> None:
    db_file = tmp_path / "mig_chain.db"
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", build_sqlite_url(str(db_file)))

    command.upgrade(cfg, "head")
    engine = create_db_engine(str(db_file))
    try:
        insp = inspect(engine)
        proj_fks = {(tuple(fk["constrained_columns"]), fk["referred_table"]) for fk in insp.get_foreign_keys("projects")}
        rep_fks = {(tuple(fk["constrained_columns"]), fk["referred_table"]) for fk in insp.get_foreign_keys("repairs")}
        assert (("owner_id",), "users") in proj_fks
        assert (("project_id",), "projects") in rep_fks
        assert (("project_file_id",), "project_files") in rep_fks
        assert (("analysis_id",), "code_analyses") in rep_fks
    finally:
        engine.dispose()

    # Downgrade to 0005 removes only 0006 constraints
    command.downgrade(cfg, "0005_bug_finding_lifecycle")
    engine = create_db_engine(str(db_file))
    try:
        insp = inspect(engine)
        proj_fks = {(tuple(fk["constrained_columns"]), fk["referred_table"]) for fk in insp.get_foreign_keys("projects")}
        rep_fks = {(tuple(fk["constrained_columns"]), fk["referred_table"]) for fk in insp.get_foreign_keys("repairs")}
        assert (("owner_id",), "users") not in proj_fks
        assert (("project_id",), "projects") not in rep_fks
        assert (("bug_finding_id",), "bug_findings") in rep_fks
    finally:
        engine.dispose()

    # Re-upgrade and repeat upgrade are idempotent
    command.upgrade(cfg, "head")
    command.upgrade(cfg, "head")


def test_migration_0006_postgresql_uses_alter_table_not_table_recreation() -> None:
    mig = _load_migration_0006()
    sql_buf = io.StringIO()
    ctx = MigrationContext.configure(
        dialect_name="postgresql",
        opts={"as_sql": True, "output_buffer": sql_buf},
    )

    fake_inspector = MagicMock()
    fake_inspector.get_foreign_keys.return_value = []
    fake_inspector.get_indexes.return_value = []

    fake_bind = MagicMock()
    fake_bind.dialect.name = "postgresql"
    fake_bind.execute.return_value.fetchall.return_value = []

    with Operations.context(ctx):
        with patch.object(mig.op, "get_bind", return_value=fake_bind), patch.object(
            mig.sa, "inspect", return_value=fake_inspector
        ):
            mig.upgrade()

    ddl = sql_buf.getvalue()
    assert "ALTER TABLE projects ADD CONSTRAINT fk_projects_owner_id_users FOREIGN KEY(owner_id) REFERENCES users (id) ON DELETE CASCADE" in ddl
    assert "ALTER TABLE repairs ADD CONSTRAINT fk_repairs_project_id_projects FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE" in ddl
    assert "ALTER TABLE repairs ADD CONSTRAINT fk_repairs_project_file_id_project_files FOREIGN KEY(project_file_id) REFERENCES project_files (id) ON DELETE SET NULL" in ddl
    assert "ALTER TABLE repairs ADD CONSTRAINT fk_repairs_analysis_id_code_analyses FOREIGN KEY(analysis_id) REFERENCES code_analyses (id) ON DELETE SET NULL" in ddl
    assert "DROP TABLE" not in ddl


# ---------------------------------------------------------------------------
# Stage C: Supabase Storage & DB Consistency Failure-Injection Tests
# ---------------------------------------------------------------------------


def _make_mock_http_class(store: dict[str, bytes], *, fail_on=None):
    class _Resp:
        def __init__(self, status_code: int, content: bytes = b"") -> None:
            self.status_code = status_code
            self.content = content

    class _Client:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url: str, headers=None, content=None, json=None):
            key = url.split("/object/fixmate-workspaces/", 1)[1]
            if fail_on:
                res = fail_on("post", key)
                if isinstance(res, Exception):
                    raise res
                if isinstance(res, int):
                    return _Resp(res)
            store[key] = content or b""
            return _Resp(200)

        def get(self, url: str, headers=None):
            key = url.split("/object/fixmate-workspaces/", 1)[1]
            if fail_on:
                res = fail_on("get", key)
                if isinstance(res, Exception):
                    raise res
                if isinstance(res, int):
                    return _Resp(res)
            return _Resp(200, store[key]) if key in store else _Resp(404)

        def delete(self, url: str, headers=None):
            key = url.split("/object/fixmate-workspaces/", 1)[1]
            if fail_on:
                res = fail_on("delete", key)
                if isinstance(res, Exception):
                    raise res
                if isinstance(res, int):
                    return _Resp(res)
            if key not in store:
                return _Resp(404)
            store.pop(key, None)
            return _Resp(200)

    return _Client


def test_storage_consistency_upload_timeout_and_db_commit_failure(tmp_path: Path) -> None:
    store: dict[str, bytes] = {}
    settings = _make_supa_settings(tmp_path, "c1.db")

    # 1. Timeout during create_managed_file leaves no DB row and no local file
    fail_timeout = _make_mock_http_class(store, fail_on=lambda m, k: httpx.ReadTimeout("timeout") if m == "post" else None)
    with patch("app.services.storage_service.httpx.Client", fail_timeout):
        app = create_app(settings)
        with TestClient(app) as client:
            login_test_client(client, TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD)
            proj = client.post("/api/v1/projects", json={"name": "C1", "language": "Python"}).json()
            pid = proj["id"]
            res = client.post(
                f"/api/v1/projects/{pid}/files/create",
                json={"relative_path": "a.py", "content": "print(1)\n"},
            )
            assert res.status_code == 503
            assert res.json()["error"]["code"] == "STORAGE_UNAVAILABLE"
            assert client.get(f"/api/v1/projects/{pid}/files").json() == []
            assert not (Path(proj["root_path"]) / "a.py").exists()

    # 2. Successful upload followed by DB commit failure triggers compensating remote delete
    ok_client = _make_mock_http_class(store)
    with patch("app.services.storage_service.httpx.Client", ok_client):
        app = create_app(settings)
        with TestClient(app) as client:
            login_test_client(client, TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD)
            pid = client.get("/api/v1/projects").json()[0]["id"]
            with patch("app.services.domain_service._commit_or_raise", side_effect=AppException("db err", "DB_ERR", 500)):
                res = client.post(
                    f"/api/v1/projects/{pid}/files/create",
                    json={"relative_path": "b.py", "content": "print(2)\n"},
                )
                assert res.status_code == 500
            assert f"users/1/projects/{pid}/b.py" not in store


def test_storage_consistency_partial_multifile_upload_and_retry_idempotency(tmp_path: Path) -> None:
    store: dict[str, bytes] = {}
    settings = _make_supa_settings(tmp_path, "c2.db")
    should_fail = {"second": True}

    def _fail_second(method, key):
        if method == "post" and key.endswith("two.py") and should_fail["second"]:
            return 500
        return None

    with patch("app.services.storage_service.httpx.Client", _make_mock_http_class(store, fail_on=_fail_second)):
        app = create_app(settings)
        with TestClient(app) as client:
            login_test_client(client, TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD)
            proj = client.post("/api/v1/projects", json={"name": "C2", "language": "Python"}).json()
            pid = proj["id"]

            # Partial failure rolls back file 1 from remote, local, and DB
            res = client.post(
                f"/api/v1/projects/{pid}/files/upload",
                json={
                    "files": [
                        {"relative_path": "one.py", "content": "x = 1\n"},
                        {"relative_path": "two.py", "content": "x = 2\n"},
                    ]
                },
            )
            assert res.status_code == 502
            assert res.json()["error"]["code"] == "STORAGE_UPLOAD_FAILED"
            assert store == {}
            assert client.get(f"/api/v1/projects/{pid}/files").json() == []
            assert not (Path(proj["root_path"]) / "one.py").exists()

            # Retry after transient failure succeeds idempotently
            should_fail["second"] = False
            retry = client.post(
                f"/api/v1/projects/{pid}/files/upload",
                json={
                    "files": [
                        {"relative_path": "one.py", "content": "x = 1\n"},
                        {"relative_path": "two.py", "content": "x = 2\n"},
                    ]
                },
            )
            assert retry.status_code == 201
            assert retry.json()["uploaded_count"] == 2
            assert f"users/1/projects/{pid}/one.py" in store
            assert f"users/1/projects/{pid}/two.py" in store


def test_storage_consistency_edit_delete_repair_rollback_and_isolation(tmp_path: Path) -> None:
    store: dict[str, bytes] = {}
    settings = _make_supa_settings(tmp_path, "c3.db")
    state = {"fail_post": False, "fail_delete": False}

    def _injector(method, key):
        if method == "post" and state["fail_post"]:
            return httpx.ConnectError("down")
        if method == "delete" and state["fail_delete"]:
            return 503
        return None

    with patch("app.services.storage_service.httpx.Client", _make_mock_http_class(store, fail_on=_injector)):
        app = create_app(settings)
        with TestClient(app) as client:
            login_test_client(client, TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD)
            proj = client.post("/api/v1/projects", json={"name": "C3", "language": "Python"}).json()
            pid = proj["id"]
            orig_code = "def f(x):\n    return eval(x)\n"
            fobj = client.post(
                f"/api/v1/projects/{pid}/files/create",
                json={"relative_path": "app.py", "content": orig_code},
            ).json()

            # Edit fails on remote upload -> local & DB & remote stay at original
            state["fail_post"] = True
            edit_fail = client.put(
                f"/api/v1/projects/{pid}/files/{fobj['id']}/content",
                json={"content": "x = 2\n", "expected_sha256": fobj["sha256_hash"]},
            )
            assert edit_fail.status_code == 503
            assert store[f"users/1/projects/{pid}/app.py"] == orig_code.encode("utf-8")
            assert (Path(proj["root_path"]) / "app.py").read_text(encoding="utf-8") == orig_code

            # Analyze & generate repair
            state["fail_post"] = False
            ana = client.post(f"/api/v1/projects/{pid}/analyze", json={"use_gemini": False}).json()
            fid = client.get(f"/api/v1/analyses/{ana['id']}/findings").json()[0]["id"]
            fixed_code = "import ast\n\n\ndef f(x):\n    return ast.literal_eval(x)\n"
            with patch.object(
                GeminiRepairService,
                "_call_gemini_sync",
                return_value=json.dumps({
                    "summary": "Safe",
                    "explanation": "Safe",
                    "expected_impact": "Safe",
                    "potential_risks": "None",
                    "verification_recommendations": "Re-scan",
                    "proposed_content": fixed_code,
                }),
            ):
                rep = client.post(
                    "/api/v1/repairs/generate",
                    json={"project_id": pid, "file_id": fobj["id"], "analysis_id": ana["id"], "finding_id": fid},
                ).json()
            client.post(f"/api/v1/repairs/{rep['id']}/approve", json={})

            # Apply fails on remote upload -> repair NOT marked applied, retry succeeds
            state["fail_post"] = True
            app_fail = client.post(
                f"/api/v1/repairs/{rep['id']}/apply",
                json={"expected_original_sha256": fobj["sha256_hash"]},
            )
            assert app_fail.status_code == 503
            assert client.get(f"/api/v1/repairs/{rep['id']}").json()["application_status"] == "not_applied"

            state["fail_post"] = False
            applied = client.post(
                f"/api/v1/repairs/{rep['id']}/apply",
                json={"expected_original_sha256": fobj["sha256_hash"]},
            ).json()
            assert applied["application_status"] == "applied"
            assert store[f"users/1/projects/{pid}/app.py"] == fixed_code.encode("utf-8")

            # Rollback fails on remote upload -> repair remains applied, retry succeeds
            state["fail_post"] = True
            rb_fail = client.post(
                f"/api/v1/repairs/{rep['id']}/rollback",
                json={"expected_current_sha256": applied["proposed_sha256"]},
            )
            assert rb_fail.status_code == 503
            assert client.get(f"/api/v1/repairs/{rep['id']}").json()["application_status"] == "applied"

            state["fail_post"] = False
            rb_ok = client.post(
                f"/api/v1/repairs/{rep['id']}/rollback",
                json={"expected_current_sha256": applied["proposed_sha256"]},
            )
            assert rb_ok.status_code == 200
            assert rb_ok.json()["application_status"] == "rolled_back"
            assert store[f"users/1/projects/{pid}/app.py"] == orig_code.encode("utf-8")

            # Remote delete failure preserves project ownership & file; retry succeeds
            state["fail_delete"] = True
            del_fail = client.delete(f"/api/v1/projects/{pid}")
            assert del_fail.status_code == 502
            assert client.get(f"/api/v1/projects/{pid}").status_code == 200

            # Cross-owner cannot delete admin's project or objects
            client.post("/api/v1/auth/logout")
            client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Other",
                    "email": "other@example.com",
                    "password": "OtherUser123!",
                    "confirm_password": "OtherUser123!",
                },
            )
            login_test_client(client, "other@example.com", "OtherUser123!")
            state["fail_delete"] = False
            assert client.delete(f"/api/v1/projects/{pid}").status_code in (403, 404)
            assert f"users/1/projects/{pid}/app.py" in store

            # Owner retry deletes remote + DB cleanly
            client.post("/api/v1/auth/logout")
            login_test_client(client, TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD)
            assert client.delete(f"/api/v1/projects/{pid}").status_code == 204
            assert store == {}


# ---------------------------------------------------------------------------
# Stage D: Workspace Hydration Integrity Tests
# ---------------------------------------------------------------------------


def test_workspace_hydration_hash_reconciliation_failures_and_security(tmp_path: Path) -> None:
    settings = _make_supa_settings(tmp_path, "hyd.db")
    engine = create_db_engine(settings.resolved_database_url)
    session_factory = create_session_factory(engine)
    init_db(engine, session_factory, settings=settings, allow_create_all=True)
    path_sec = PathSecurityService(settings)
    storage = StorageService(settings)

    proj_root = tmp_path / "workspaces" / "hydproj"
    proj_root.mkdir(parents=True, exist_ok=True)
    valid_bytes = b"print('remote')\n"
    valid_sha = hashlib.sha256(valid_bytes).hexdigest()
    second_bytes = b"x = 42\n"
    second_sha = hashlib.sha256(second_bytes).hexdigest()

    with session_factory() as db:
        admin = db.query(User).filter(User.role == "admin").one()
        proj = Project(
            owner_id=admin.id,
            name="HydProj",
            root_path=str(proj_root),
            language="Python",
            status="active",
        )
        db.add(proj)
        db.flush()
        db.add_all([
            ProjectFile(
                project_id=proj.id,
                relative_path="main.py",
                file_name="main.py",
                extension=".py",
                language="Python",
                size_bytes=len(valid_bytes),
                sha256_hash=valid_sha,
                status="active",
            ),
            ProjectFile(
                project_id=proj.id,
                relative_path="utils.py",
                file_name="utils.py",
                extension=".py",
                language="Python",
                size_bytes=len(second_bytes),
                sha256_hash=second_sha,
                status="active",
            ),
        ])
        db.commit()
        pid = proj.id

        store = {
            f"users/{admin.id}/projects/{pid}/main.py": valid_bytes,
            f"users/{admin.id}/projects/{pid}/utils.py": second_bytes,
        }
        get_calls: list[str] = []

        def _track_get(method, key):
            if method == "get":
                get_calls.append(key)
            return None

        # 1. Matching local hash avoids unnecessary download; missing file is hydrated
        (proj_root / "main.py").write_bytes(valid_bytes)
        with patch("app.services.storage_service.httpx.Client", _make_mock_http_class(store, fail_on=_track_get)):
            storage.hydrate_local_workspace(db, proj, path_sec)
        assert not any(k.endswith("main.py") for k in get_calls)
        assert (proj_root / "utils.py").read_bytes() == second_bytes

        # 2. Stale local file (hash mismatch) is reconciled with remote
        (proj_root / "main.py").write_bytes(b"print('stale')\n")
        with patch("app.services.storage_service.httpx.Client", _make_mock_http_class(store)):
            storage.hydrate_local_workspace(db, proj, path_sec, relative_paths=["main.py"])
        assert (proj_root / "main.py").read_bytes() == valid_bytes

        # 3. Corrupt remote content (wrong hash) preserves local file and raises STORAGE_INTEGRITY_ERROR
        (proj_root / "main.py").write_bytes(b"print('local-before-corrupt')\n")
        corrupt_store = dict(store)
        corrupt_store[f"users/{admin.id}/projects/{pid}/main.py"] = b"corrupt!"
        with patch("app.services.storage_service.httpx.Client", _make_mock_http_class(corrupt_store)):
            with pytest.raises(AppException) as exc:
                storage.hydrate_local_workspace(db, proj, path_sec, relative_paths=["main.py"])
            assert exc.value.code == "STORAGE_INTEGRITY_ERROR"
        assert (proj_root / "main.py").read_bytes() == b"print('local-before-corrupt')\n"

        # 4. Missing remote object & network failure preserve existing local file
        with patch("app.services.storage_service.httpx.Client", _make_mock_http_class({})):
            with pytest.raises(AppException) as miss:
                storage.hydrate_local_workspace(db, proj, path_sec, relative_paths=["main.py"])
            assert miss.value.code == "STORAGE_OBJECT_NOT_FOUND"
        assert (proj_root / "main.py").read_bytes() == b"print('local-before-corrupt')\n"

        with patch(
            "app.services.storage_service.httpx.Client",
            _make_mock_http_class(store, fail_on=lambda m, k: httpx.ConnectError("down") if m == "get" else None),
        ):
            with pytest.raises(AppException) as net:
                storage.hydrate_local_workspace(db, proj, path_sec, relative_paths=["main.py"])
            assert net.value.code == "STORAGE_UNAVAILABLE"

        # 5. Traversal / absolute / encoded traversal / symlink escape rejected
        for bad_rel in ("../secret.py", "/etc/passwd", "C:/evil.py", "%2e%2e%2fsecret.py"):
            with pytest.raises(AppException):
                storage.hydrate_local_workspace(db, proj, path_sec, relative_paths=[bad_rel])

        outside = tmp_path / "outside.py"
        outside.write_text("SECRET", encoding="utf-8")
        sym_path = proj_root / "escape.py"
        try:
            os.symlink(outside, sym_path)
        except OSError:
            sym_path = None
        if sym_path is not None:
            with pytest.raises(AppException):
                storage.hydrate_local_workspace(db, proj, path_sec, relative_paths=["escape.py"])

    engine.dispose()
