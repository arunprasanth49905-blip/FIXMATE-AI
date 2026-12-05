"""Database, SQLAlchemy 2.0 ORM, and Alembic migration tests."""

import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.db.session import (
    build_sqlite_url,
    check_db_health,
    create_db_engine,
    create_session_factory,
    init_db,
)
from app.models import (
    BugFinding,
    CodeAnalysis,
    Project,
    ProjectFile,
    Repair,
    RepairHistory,
    SystemMetadata,
)


def test_engine_initialization_and_health(tmp_path: Path) -> None:
    db_file = tmp_path / "engine_test.db"
    engine = create_db_engine(str(db_file))
    factory = create_session_factory(engine)
    init_db(engine, factory, allow_create_all=True)

    health = check_db_health(engine)
    assert health["status"] == "connected"
    assert health["engine"] == "sqlite"

    table_names = set(inspect(engine).get_table_names())
    assert {
        "system_metadata",
        "projects",
        "project_files",
        "code_analyses",
        "bug_findings",
        "repairs",
        "repair_history",
    }.issubset(table_names)
    engine.dispose()


def test_session_rollback_and_foreign_keys(tmp_path: Path) -> None:
    db_file = tmp_path / "fk_test.db"
    engine = create_db_engine(str(db_file))
    factory = create_session_factory(engine)
    init_db(engine, factory, allow_create_all=True)

    with factory() as session:
        fk_enabled = session.execute(text("PRAGMA foreign_keys")).scalar()
        assert fk_enabled == 1

        # Foreign key violation must raise IntegrityError
        bad_analysis = CodeAnalysis(project_id=9999, trigger_source="manual")
        session.add(bad_analysis)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

    engine.dispose()


def test_models_relationships_and_unique_constraints(tmp_path: Path) -> None:
    db_file = tmp_path / "rel_test.db"
    engine = create_db_engine(str(db_file))
    factory = create_session_factory(engine)
    init_db(engine, factory, allow_create_all=True)

    with factory() as session:
        project = Project(name="core-app", root_path="D:/repos/core-app", language="Python")
        session.add(project)
        session.flush()

        pfile = ProjectFile(project_id=project.id, relative_path="app/main.py", size_bytes=128)
        session.add(pfile)
        session.flush()

        analysis = CodeAnalysis(project_id=project.id, status="completed", total_files_scanned=1)
        session.add(analysis)
        session.flush()

        finding = BugFinding(
            analysis_id=analysis.id,
            project_file_id=pfile.id,
            title="Unhandled None",
            description="Potential AttributeError",
            severity="high",
        )
        session.add(finding)
        session.flush()

        repair = Repair(bug_finding_id=finding.id, summary="Add None guard")
        session.add(repair)
        session.flush()

        history = RepairHistory(
            repair_id=repair.id,
            action="created",
            previous_status=None,
            new_status="proposed",
        )
        session.add(history)
        session.commit()

        assert len(project.files) == 1
        assert len(project.analyses) == 1
        assert len(analysis.findings) == 1
        assert len(finding.repairs) == 1
        assert len(repair.history) == 1

        # Duplicate Project name violates unique constraint
        dup_project = Project(name="core-app", root_path="D:/repos/other-path")
        session.add(dup_project)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

    engine.dispose()


def test_alembic_preserves_existing_phase1_database(tmp_path: Path) -> None:
    db_file = tmp_path / "legacy_phase1.db"
    conn = sqlite3.connect(db_file)
    conn.execute(
        """
        CREATE TABLE system_metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )
    conn.execute(
        "INSERT INTO system_metadata (key, value) VALUES ('schema_version', '1')"
    )
    conn.commit()
    conn.close()

    backend_dir = Path(__file__).resolve().parent.parent
    alembic_cfg = Config(str(backend_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", build_sqlite_url(str(db_file)))

    command.upgrade(alembic_cfg, "head")

    verify = sqlite3.connect(db_file)
    rows = verify.execute("SELECT key, value FROM system_metadata").fetchall()
    tables = {
        r[0]
        for r in verify.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    verify.close()

    assert ("schema_version", "1") in rows
    assert {"projects", "project_files", "code_analyses", "bug_findings", "repairs", "repair_history"}.issubset(tables)
