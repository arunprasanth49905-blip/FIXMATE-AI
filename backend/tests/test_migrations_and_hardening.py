"""Migration 0006, SQLite FK enforcement, startup authority, and Render config tests."""

import shutil
import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.db.session import (
    build_sqlite_url,
    create_db_engine,
    create_session_factory,
    init_db,
)
from app.main import create_app
from app.models import BugFinding, CodeAnalysis, Project, ProjectFile, Repair, User
from app.services.auth_service import hash_password

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent


def _alembic_config(db_file: Path) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", build_sqlite_url(str(db_file)))
    return cfg


def _fk_signatures(db_file: Path, table: str) -> list[tuple[tuple[str, ...], str, tuple[str, ...], str]]:
    engine = create_db_engine(str(db_file))
    try:
        fks = inspect(engine).get_foreign_keys(table)
        return sorted(
            (
                tuple(fk["constrained_columns"]),
                str(fk["referred_table"]),
                tuple(fk["referred_columns"]),
                str((fk.get("options") or {}).get("ondelete") or "NO ACTION").upper(),
            )
            for fk in fks
        )
    finally:
        engine.dispose()


def _index_names(db_file: Path, table: str) -> set[str]:
    engine = create_db_engine(str(db_file))
    try:
        return {idx["name"] for idx in inspect(engine).get_indexes(table)}
    finally:
        engine.dispose()


def test_fresh_database_base_to_head_and_foreign_keys(tmp_path: Path) -> None:
    db_file = tmp_path / "fresh.db"
    cfg = _alembic_config(db_file)
    command.upgrade(cfg, "head")

    proj_fks = _fk_signatures(db_file, "projects")
    assert (("owner_id",), "users", ("id",), "CASCADE") in proj_fks

    rep_fks = _fk_signatures(db_file, "repairs")
    assert (("bug_finding_id",), "bug_findings", ("id",), "CASCADE") in rep_fks
    assert (("project_id",), "projects", ("id",), "CASCADE") in rep_fks
    assert (("project_file_id",), "project_files", ("id",), "SET NULL") in rep_fks
    assert (("analysis_id",), "code_analyses", ("id",), "SET NULL") in rep_fks

    conn = sqlite3.connect(db_file)
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    conn.close()


def test_populated_0005_to_0006_upgrade_downgrade_and_reupgrade(tmp_path: Path) -> None:
    db_file = tmp_path / "populated_0005.db"
    cfg = _alembic_config(db_file)
    command.upgrade(cfg, "0005_bug_finding_lifecycle")

    # Seed realistic linked records at 0005
    engine = create_db_engine(str(db_file))
    factory = create_session_factory(engine)
    with factory() as s:
        u = User(
            full_name="Owner One",
            email="owner1@example.com",
            password_hash=hash_password("UserPass123"),
            role="user",
            is_active=True,
        )
        s.add(u)
        s.flush()
        p = Project(owner_id=u.id, name="Proj1", root_path=str(tmp_path / "p1"))
        s.add(p)
        s.flush()
        pf = ProjectFile(project_id=p.id, relative_path="app.py", size_bytes=12)
        s.add(pf)
        s.flush()
        ana = CodeAnalysis(project_id=p.id, status="completed", total_files_scanned=1)
        s.add(ana)
        s.flush()
        bf = BugFinding(
            analysis_id=ana.id,
            project_file_id=pf.id,
            title="Eval call",
            description="Unsafe eval",
            severity="critical",
            status="open",
        )
        s.add(bf)
        s.flush()
        rep = Repair(
            bug_finding_id=bf.id,
            project_id=p.id,
            project_file_id=pf.id,
            analysis_id=ana.id,
            summary="Replace eval",
        )
        s.add(rep)
        s.commit()
        uid, pid, pfid, aid, bfid, rid = u.id, p.id, pf.id, ana.id, bf.id, rep.id
    engine.dispose()

    # Upgrade 0005 -> 0006
    command.upgrade(cfg, "head")

    assert (("owner_id",), "users", ("id",), "CASCADE") in _fk_signatures(db_file, "projects")
    rep_fks = _fk_signatures(db_file, "repairs")
    assert len(rep_fks) == 4
    assert {"ix_projects_owner_id", "ix_projects_status"}.issubset(_index_names(db_file, "projects"))
    assert {
        "ix_repairs_bug_finding_id",
        "ix_repairs_status",
        "ix_repairs_project_id",
        "ix_repairs_project_file_id",
        "ix_repairs_analysis_id",
        "ix_repairs_approval_status",
        "ix_repairs_application_status",
    }.issubset(_index_names(db_file, "repairs"))

    conn = sqlite3.connect(db_file)
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert conn.execute("SELECT id, owner_id FROM projects").fetchall() == [(pid, uid)]
    assert conn.execute(
        "SELECT id, bug_finding_id, project_id, project_file_id, analysis_id FROM repairs"
    ).fetchall() == [(rid, bfid, pid, pfid, aid)]
    conn.close()

    # Downgrade 0006 -> 0005 removes only the 4 new constraints, preserving bug_finding_id & data
    command.downgrade(cfg, "0005_bug_finding_lifecycle")
    assert _fk_signatures(db_file, "projects") == []
    assert _fk_signatures(db_file, "repairs") == [
        (("bug_finding_id",), "bug_findings", ("id",), "CASCADE")
    ]
    conn = sqlite3.connect(db_file)
    assert conn.execute("SELECT COUNT(*) FROM repairs").fetchone()[0] == 1
    conn.close()

    # Re-upgrade 0005 -> 0006 succeeds
    command.upgrade(cfg, "head")
    assert len(_fk_signatures(db_file, "repairs")) == 4


def test_migration_0006_aborts_on_orphans_without_modifying_records(tmp_path: Path) -> None:
    db_file = tmp_path / "orphan.db"
    cfg = _alembic_config(db_file)
    command.upgrade(cfg, "0005_bug_finding_lifecycle")

    conn = sqlite3.connect(db_file)
    conn.execute(
        "INSERT INTO projects (name, root_path, status, created_at, updated_at, owner_id) "
        "VALUES ('OrphanProj', 'D:/ws/orphan', 'active', '2026-12-05', '2026-12-05', 999)"
    )
    conn.commit()
    conn.close()

    with pytest.raises(RuntimeError, match="orphaned references in projects.owner_id"):
        command.upgrade(cfg, "head")

    # Verify record was not deleted or rewritten and revision stayed at 0005
    conn = sqlite3.connect(db_file)
    assert conn.execute("SELECT owner_id FROM projects").fetchall() == [(999,)]
    assert conn.execute("SELECT version_num FROM alembic_version").fetchall() == [
        ("0005_bug_finding_lifecycle",)
    ]
    conn.close()


def test_migration_0006_avoids_duplicate_fks_when_already_present(tmp_path: Path) -> None:
    db_file = tmp_path / "already_has_fks.db"
    cfg = _alembic_config(db_file)
    command.upgrade(cfg, "head")

    # Stamp back to 0005 and run upgrade again to simulate pre-existing FKs
    command.stamp(cfg, "0005_bug_finding_lifecycle")
    command.upgrade(cfg, "head")

    assert len(_fk_signatures(db_file, "projects")) == 1
    assert len(_fk_signatures(db_file, "repairs")) == 4


def test_disposable_copy_of_real_db_if_present_remains_valid(tmp_path: Path) -> None:
    real_db = BACKEND_DIR / "fixmate.db"
    if not real_db.exists():
        pytest.skip("No local fixmate.db present")

    copy_db = tmp_path / "fixmate_copy.db"
    shutil.copy2(real_db, copy_db)
    cfg = _alembic_config(copy_db)
    command.upgrade(cfg, "head")

    conn = sqlite3.connect(copy_db)
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    conn.close()


def test_startup_enforces_alembic_authority_and_production_jwt_secret(tmp_path: Path) -> None:
    empty_db = tmp_path / "unmigrated.db"
    dev_settings = Settings(
        app_env="development",
        database_url=build_sqlite_url(str(empty_db)),
        allowed_workspace_roots=[str(tmp_path / "ws")],
        jwt_secret_key="dev-secret-key-0123456789abcdef",
    )
    engine = create_db_engine(str(empty_db))
    factory = create_session_factory(engine)
    with pytest.raises(RuntimeError, match="alembic upgrade head"):
        init_db(engine, factory, settings=dev_settings)
    engine.dispose()

    # Production without JWT_SECRET_KEY fails fast at startup
    prod_settings = Settings(
        app_env="production",
        database_url=build_sqlite_url(str(empty_db)),
        allowed_workspace_roots=[str(tmp_path / "ws")],
        jwt_secret_key="",
    )
    app = create_app(prod_settings)
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY must be configured in production"):
        with TestClient(app):
            pass

    # Migrated DB starts cleanly in development and does not duplicate admin
    migrated_db = tmp_path / "migrated.db"
    command.upgrade(_alembic_config(migrated_db), "head")
    m_settings = Settings(
        app_env="development",
        database_url=build_sqlite_url(str(migrated_db)),
        allowed_workspace_roots=[str(tmp_path / "ws")],
        jwt_secret_key="dev-secret-key-0123456789abcdef",
        admin_password="BootstrapAdmin123!",
    )
    m_engine = create_db_engine(str(migrated_db))
    m_factory = create_session_factory(m_engine)
    init_db(m_engine, m_factory, settings=m_settings)
    init_db(m_engine, m_factory, settings=m_settings)
    with m_factory() as s:
        admins = s.execute(text("SELECT id, email FROM users WHERE role = 'admin'")).fetchall()
        assert len(admins) == 1
    m_engine.dispose()


def test_runtime_sqlite_foreign_key_enforcement_and_cascade_behavior(tmp_path: Path) -> None:
    db_file = tmp_path / "fk_runtime.db"
    command.upgrade(_alembic_config(db_file), "head")

    engine = create_db_engine(str(db_file))
    factory = create_session_factory(engine)
    with factory() as s:
        assert s.execute(text("PRAGMA foreign_keys")).scalar() == 1

        # Invalid project owner_id rejected
        s.add(Project(owner_id=99999, name="BadOwner", root_path=str(tmp_path / "bad")))
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()

        u = User(
            full_name="FK User",
            email="fk@example.com",
            password_hash=hash_password("UserPass123"),
            role="user",
            is_active=True,
        )
        s.add(u)
        s.flush()
        p = Project(owner_id=u.id, name="FKProj", root_path=str(tmp_path / "fkproj"))
        s.add(p)
        s.flush()
        pf = ProjectFile(project_id=p.id, relative_path="a.py", size_bytes=5)
        s.add(pf)
        s.flush()
        ana = CodeAnalysis(project_id=p.id, status="completed")
        s.add(ana)
        s.flush()
        bf = BugFinding(
            analysis_id=ana.id,
            project_file_id=pf.id,
            title="Bug",
            description="Desc",
            severity="low",
        )
        s.add(bf)
        s.flush()
        rep = Repair(
            bug_finding_id=bf.id,
            project_id=p.id,
            project_file_id=pf.id,
            analysis_id=ana.id,
            summary="Fix",
        )
        s.add(rep)
        s.commit()

        # Deleting project_file sets repairs.project_file_id -> NULL
        s.delete(pf)
        s.commit()
        s.refresh(rep)
        assert rep.project_file_id is None

        # Deleting user cascades to project -> repairs
        s.delete(u)
        s.commit()
        assert s.get(Project, p.id) is None
        assert s.get(Repair, rep.id) is None
    engine.dispose()


def test_render_yaml_and_env_example_configuration() -> None:
    render_text = (REPO_ROOT / "render.yaml").read_text(encoding="utf-8")
    assert "alembic upgrade head && uvicorn app.main:app" in render_text
    assert "JWT_SECRET_KEY" in render_text
    assert "GEMINI_API_KEY" in render_text
    assert "CORS_ORIGINS" in render_text
    assert "DATABASE_URL" in render_text

    env_example = (BACKEND_DIR / ".env.example").read_text(encoding="utf-8")
    for key in ("JWT_SECRET_KEY", "GEMINI_API_KEY", "CORS_ORIGINS", "DATABASE_URL"):
        assert key in env_example
