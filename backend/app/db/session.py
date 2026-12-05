"""SQLAlchemy 2.0 engine, session factory, FastAPI dependency, and health checks."""

import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator, Optional

from fastapi import Request
from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.logging import get_logger
from app.db.base import Base

if TYPE_CHECKING:
    from app.core.config import Settings

logger = get_logger(__name__)


def build_sqlite_url(sqlite_path: str) -> str:
    """Convert a filesystem path or ':memory:' into a SQLAlchemy SQLite URL."""
    if sqlite_path == ":memory:":
        return "sqlite:///:memory:"
    normalized = Path(sqlite_path).as_posix()
    return f"sqlite:///{normalized}"


def create_db_engine(sqlite_path: str, echo: bool = False) -> Engine:
    """Create a configured SQLAlchemy 2.0 Engine for SQLite."""
    if sqlite_path != ":memory:":
        Path(sqlite_path).parent.mkdir(parents=True, exist_ok=True)

    url = build_sqlite_url(sqlite_path)
    engine_kwargs: dict[str, Any] = {
        "echo": echo,
        "connect_args": {"check_same_thread": False, "timeout": 15.0},
    }
    if sqlite_path == ":memory:":
        engine_kwargs["poolclass"] = StaticPool

    engine = create_engine(url, **engine_kwargs)

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_conn: Any, _connection_record: Any) -> None:
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a SQLAlchemy 2.0 session factory bound to the given engine."""
    return sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        class_=Session,
    )


_REQUIRED_TABLES = frozenset({
    "system_metadata",
    "users",
    "projects",
    "project_files",
    "code_analyses",
    "bug_findings",
    "repairs",
    "repair_history",
})


def init_db(
    engine: Engine,
    session_factory: sessionmaker[Session],
    *,
    settings: Optional["Settings"] = None,
    allow_create_all: Optional[bool] = None,
) -> None:
    """Verify Alembic-managed schema (or create isolated test schema) and bootstrap admin."""
    import app.models  # noqa: F401 - ensure all ORM models are registered on Base.metadata
    from app.core.config import get_settings
    from app.models.system_metadata import SystemMetadata
    from app.services.auth_service import AuthService

    resolved_settings = settings or get_settings()
    is_isolated_test_db = (
        allow_create_all
        if allow_create_all is not None
        else (
            resolved_settings.app_env.lower() == "test"
            or str(engine.url) == "sqlite:///:memory:"
        )
    )

    if is_isolated_test_db:
        Base.metadata.create_all(bind=engine)
    else:
        existing_tables = set(inspect(engine).get_table_names())
        missing = sorted(_REQUIRED_TABLES - existing_tables)
        if missing:
            raise RuntimeError(
                "Database schema is not initialized (missing tables: "
                f"{', '.join(missing)}). Run 'alembic upgrade head' before starting the backend."
            )

    with session_factory() as session:
        existing = session.get(SystemMetadata, "schema_version")
        if existing is None:
            session.add(SystemMetadata(key="schema_version", value="3"))
            session.commit()
        AuthService.ensure_bootstrap_admin(session, resolved_settings)
        logger.info("SQLAlchemy database initialized (engine=%s)", engine.url)


def get_db(request: Request) -> Iterator[Session]:
    """FastAPI dependency yielding a managed SQLAlchemy Session per request."""
    session_factory: sessionmaker[Session] = request.app.state.session_factory
    session = session_factory()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_db_health(engine: Engine) -> dict[str, Any]:
    """Verify SQLite connectivity via SQLAlchemy engine."""
    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1")).scalar()
            ok = result == 1
            return {
                "status": "connected" if ok else "degraded",
                "engine": "sqlite",
                "sqlite_version": sqlite3.sqlite_version,
            }
    except SQLAlchemyError as exc:
        logger.error("SQLAlchemy health check failed: %s", exc)
        return {
            "status": "error",
            "engine": "sqlite",
            "sqlite_version": sqlite3.sqlite_version,
            "error": "Database connectivity check failed.",
        }
