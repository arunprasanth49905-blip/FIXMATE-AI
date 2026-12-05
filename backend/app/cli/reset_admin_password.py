"""Secure interactive CLI command to reset the single administrator password."""

import getpass
from pathlib import Path
import sys
from typing import Optional

from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.exceptions import AppException
from app.db.session import create_db_engine, create_session_factory
from app.models.user import User
from app.services.auth_service import AuthService


def run_reset_admin_password(settings: Optional[Settings] = None) -> int:
    """Prompt securely without echo and update the existing administrator password."""
    resolved = settings or get_settings()
    if resolved.is_sqlite:
        sqlite_path = resolved.sqlite_path
        if sqlite_path != ":memory:" and not Path(sqlite_path).exists():
            print(f"Error: Database file not found at '{sqlite_path}'.", file=sys.stderr)
            return 1

    engine = create_db_engine(resolved.resolved_database_url)
    session_factory = create_session_factory(engine)
    try:
        with session_factory() as db:
            admin = db.scalar(select(User).where(User.role == "admin"))
            if admin is None:
                print("Error: No administrator account found in database.", file=sys.stderr)
                return 1

            print(f"Resetting password for administrator: {admin.email} (id={admin.id})")
            new_pw = getpass.getpass("Enter new administrator password: ")
            confirm_pw = getpass.getpass("Confirm new administrator password: ")

            try:
                updated = AuthService.reset_admin_password(db, new_pw, confirm_pw)
            except AppException as exc:
                print(f"Error [{exc.code}]: {exc.message}", file=sys.stderr)
                return 1

            print(
                f"Administrator password updated successfully for {updated.email} "
                f"(id={updated.id}, token_version={updated.token_version})."
            )
            return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(run_reset_admin_password())
