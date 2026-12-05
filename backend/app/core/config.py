"""Application configuration using Pydantic Settings."""

import json
from functools import lru_cache
from pathlib import Path
import secrets
from typing import List

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
PROJECT_ROOT_DIR = BACKEND_DIR.parent
_EPHEMERAL_DEV_JWT_SECRET = secrets.token_urlsafe(32)


class Settings(BaseSettings):
    """Centralized application settings loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = Field(default="FIXMATE AI")
    app_version: str = Field(default="0.1.0")
    app_phase: str = Field(default="Phase 1 - Foundation")
    app_env: str = Field(default="development")
    debug: bool = Field(default=False)

    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8001)
    cors_origins: List[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    log_level: str = Field(default="INFO")

    database_url: str = Field(default="sqlite:///./fixmate.db")

    gemini_api_key: str = Field(default="", repr=False)
    gemini_model: str = Field(default="gemini-2.5-flash")
    gemini_timeout_seconds: int = Field(default=15, ge=1, le=120)

    # Phase 3: Workspace containment & analysis limits
    allowed_workspace_roots: List[str] = Field(
        default_factory=lambda: [str(PROJECT_ROOT_DIR / "workspaces")]
    )
    max_scan_files: int = Field(default=2000, ge=1, le=50000)
    max_file_size_bytes: int = Field(default=512 * 1024, ge=1024, le=10 * 1024 * 1024)
    max_upload_files: int = Field(default=50, ge=1, le=500)
    max_upload_total_bytes: int = Field(default=2 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    max_analysis_total_bytes: int = Field(
        default=4 * 1024 * 1024, ge=4096, le=50 * 1024 * 1024
    )
    gemini_max_prompt_chars: int = Field(default=24000, ge=1000, le=100000)
    gemini_max_output_tokens: int = Field(default=2048, ge=128, le=8192)

    # Authentication, JWT & Single-Admin Bootstrap
    jwt_secret_key: str = Field(default="", repr=False)
    jwt_algorithm: str = Field(default="HS256")
    jwt_access_token_expire_minutes: int = Field(default=60, ge=5, le=1440)
    auth_cookie_name: str = Field(default="fixmate_access_token")
    csrf_cookie_name: str = Field(default="fixmate_csrf_token")
    admin_email: str = Field(default="admin@fixmate.local")
    admin_password: str = Field(default="", repr=False)
    admin_full_name: str = Field(default="System Administrator")
    auth_rate_limit_max_attempts: int = Field(default=10, ge=1, le=1000)
    auth_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)

    # Supabase Storage configuration (used when STORAGE_BACKEND=supabase)
    storage_backend: str = Field(default="local")
    supabase_url: str = Field(default="")
    supabase_service_role_key: str = Field(default="", repr=False)
    supabase_storage_bucket: str = Field(default="fixmate-workspaces")
    supabase_storage_timeout_seconds: int = Field(default=15, ge=1, le=120)

    @property
    def is_postgres(self) -> bool:
        url = (self.database_url or "").strip().lower()
        return url.startswith(("postgresql://", "postgres://", "postgresql+psycopg://"))

    @property
    def is_sqlite(self) -> bool:
        url = (self.database_url or "").strip().lower()
        return url.startswith("sqlite:///")

    @property
    def resolved_database_url(self) -> str:
        raw = (self.database_url or "").strip()
        if not raw:
            raise ValueError("DATABASE_URL must not be empty.")
        lower = raw.lower()
        if lower.startswith("postgres://"):
            return "postgresql+psycopg://" + raw[len("postgres://") :]
        if lower.startswith("postgresql://"):
            return "postgresql+psycopg://" + raw[len("postgresql://") :]
        if lower.startswith("postgresql+psycopg://"):
            return raw
        if lower.startswith("sqlite:///"):
            raw_path = raw[len("sqlite:///") :]
            if raw_path == ":memory:":
                return "sqlite:///:memory:"
            path = Path(raw_path)
            if not path.is_absolute():
                path = BACKEND_DIR / path
            return f"sqlite:///{path.as_posix()}"
        raise ValueError(
            "Unsupported DATABASE_URL scheme. Expected 'sqlite:///...' or 'postgresql://...'."
        )

    @property
    def resolved_jwt_secret(self) -> str:
        if self.jwt_secret_key and self.jwt_secret_key.strip():
            return self.jwt_secret_key.strip()
        if self.app_env.lower() == "production":
            raise RuntimeError("JWT_SECRET_KEY must be configured in production.")
        return _EPHEMERAL_DEV_JWT_SECRET

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> List[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("["):
                try:
                    parsed = json.loads(stripped)
                    if isinstance(parsed, list):
                        return [str(o).strip() for o in parsed if str(o).strip()]
                except json.JSONDecodeError:
                    pass
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        if isinstance(value, list):
            return [str(origin).strip() for origin in value if str(origin).strip()]
        return ["http://localhost:5173"]

    @field_validator("allowed_workspace_roots", mode="before")
    @classmethod
    def parse_workspace_roots(cls, value: object) -> List[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("["):
                try:
                    parsed = json.loads(stripped)
                    if isinstance(parsed, list):
                        return [str(p).strip() for p in parsed if str(p).strip()]
                except json.JSONDecodeError:
                    pass
            return [p.strip() for p in value.split(",") if p.strip()]
        if isinstance(value, list):
            return [str(p).strip() for p in value if str(p).strip()]
        return [str(PROJECT_ROOT_DIR / "workspaces")]

    @property
    def default_workspace_dir(self) -> Path:
        return PROJECT_ROOT_DIR / "workspaces"

    @property
    def is_gemini_configured(self) -> bool:
        return bool(self.gemini_api_key and self.gemini_api_key.strip())

    @property
    def sqlite_path(self) -> str:
        prefix = "sqlite:///"
        if self.database_url.startswith(prefix):
            raw_path = self.database_url[len(prefix) :]
            if raw_path == ":memory:":
                return raw_path
            path = Path(raw_path)
            if not path.is_absolute():
                path = BACKEND_DIR / path
            return str(path)
        raise ValueError("sqlite_path is only valid when DATABASE_URL uses SQLite.")


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
