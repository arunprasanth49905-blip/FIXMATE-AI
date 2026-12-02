"""SQLite foundation for Phase 1 persistence and health checks."""

import sqlite3
from pathlib import Path
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)


def init_db(db_path: str) -> None:
    """Initialize SQLite database file and Phase 1 metadata table."""
    if db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS system_metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        conn.execute(
            """
            INSERT INTO system_metadata (key, value)
            VALUES ('schema_version', '1')
            ON CONFLICT(key) DO NOTHING
            """
        )
        conn.commit()
        logger.info("SQLite database initialized at %s", db_path)
    finally:
        conn.close()


def check_db_health(db_path: str) -> dict[str, Any]:
    """Verify SQLite connectivity and return status metadata."""
    try:
        conn = sqlite3.connect(db_path, timeout=3.0)
        try:
            cursor = conn.execute("SELECT 1")
            row = cursor.fetchone()
            ok = row is not None and row[0] == 1
            return {
                "status": "connected" if ok else "degraded",
                "engine": "sqlite",
                "sqlite_version": sqlite3.sqlite_version,
            }
        finally:
            conn.close()
    except sqlite3.Error as exc:
        logger.error("SQLite health check failed: %s", exc)
        return {
            "status": "error",
            "engine": "sqlite",
            "sqlite_version": sqlite3.sqlite_version,
            "error": "Database connectivity check failed.",
        }
