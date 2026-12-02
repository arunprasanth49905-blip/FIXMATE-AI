"""System information and Gemini AI diagnostic endpoints for API v1."""

import platform
import sys

from fastapi import APIRouter, Request

from app.schemas.system import (
    AIStatusResponse,
    AITestResponse,
    SystemCapabilities,
    SystemInfoResponse,
)

router = APIRouter(prefix="/system", tags=["System"])


@router.get("/info", response_model=SystemInfoResponse, summary="Get system information")
async def get_system_info(request: Request) -> SystemInfoResponse:
    """Return runtime metadata, Phase 1 capability flags, and environment details."""
    settings = request.app.state.settings
    return SystemInfoResponse(
        app_name=settings.app_name,
        version=settings.app_version,
        phase=settings.app_phase,
        environment=settings.app_env,
        python_version=sys.version.split()[0],
        platform=f"{platform.system()} {platform.release()}",
        cors_origins=settings.cors_origins,
        capabilities=SystemCapabilities(),
    )


@router.get("/ai-status", response_model=AIStatusResponse, summary="Get Gemini AI configuration status")
async def get_ai_status(request: Request) -> AIStatusResponse:
    """Return Gemini configuration status without triggering an external API call."""
    gemini_service = request.app.state.gemini_service
    return gemini_service.get_status()


@router.post("/ai-test", response_model=AITestResponse, summary="Test Gemini AI connectivity")
async def test_ai_connection(request: Request) -> AITestResponse:
    """Explicitly test live connectivity to the configured Gemini model."""
    gemini_service = request.app.state.gemini_service
    return await gemini_service.test_connection()
