"""Schemas for health, system information, and Gemini AI status endpoints."""

from typing import Literal, Optional

from pydantic import BaseModel, Field


class DatabaseHealth(BaseModel):
    status: Literal["connected", "degraded", "error"]
    engine: str
    sqlite_version: str
    error: Optional[str] = None


class HealthResponse(BaseModel):
    status: Literal["healthy", "degraded"]
    service: str
    version: str
    phase: str
    uptime_seconds: float = Field(ge=0)
    timestamp: str
    database: DatabaseHealth


class SystemCapabilities(BaseModel):
    bug_detection: Literal["coming_soon", "available"] = "coming_soon"
    autonomous_repair: Literal["coming_soon", "available"] = "coming_soon"
    project_management: Literal["coming_soon", "available"] = "coming_soon"
    gemini_diagnostics: Literal["available"] = "available"


class SystemInfoResponse(BaseModel):
    app_name: str
    version: str
    phase: str
    environment: str
    api_version: str = "v1"
    python_version: str
    platform: str
    database_engine: str = "sqlite"
    cors_origins: list[str]
    capabilities: SystemCapabilities


class AIStatusResponse(BaseModel):
    provider: str = "google-gemini"
    sdk: str = "google-genai"
    sdk_available: bool
    configured: bool
    model: str
    status: Literal["configured", "not_configured"]
    message: str
    last_tested_at: Optional[str] = None
    last_test_success: Optional[bool] = None
    last_test_error_code: Optional[str] = None


class AITestResponse(BaseModel):
    success: bool
    provider: str = "google-gemini"
    model: str
    status: Literal[
        "connected",
        "not_configured",
        "invalid_key",
        "model_unavailable",
        "quota_exceeded",
        "timeout",
        "network_error",
        "error",
    ]
    error_code: Optional[str] = None
    message: str
    latency_ms: Optional[float] = Field(default=None, ge=0)
    response_preview: Optional[str] = None
    tested_at: str
