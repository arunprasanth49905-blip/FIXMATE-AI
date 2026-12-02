"""SQLAlchemy 2.0 engine, session factory, FastAPI dependency, and health checks."""

import sqlite3
from pathlib import Path
from typing import Any, Iterator

from fastapi import Request
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.logging import get_logger
from app.db.base import Base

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


def init_db(engine: Engine, session_factory: sessionmaker[Session]) -> None:
    """Safely initialize ORM tables without dropping or overwriting existing records."""
    import app.models  # noqa: F401 - ensure all ORM models are registered on Base.metadata
    from app.models.system_metadata import SystemMetadata

    Base.metadata.create_all(bind=engine)

    with session_factory() as session:
        existing = session.get(SystemMetadata, "schema_version")
        if existing is None:
            session.add(SystemMetadata(key="schema_version", value="2"))
            session.commit()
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
