"""FastAPI application entrypoint for FIXMATE AI."""

import time
from contextlib import asynccontextmanager
from typing import AsyncIterator, Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import get_logger, setup_logging
from app.db.session import create_db_engine, create_session_factory, init_db
from app.services.gemini_service import GeminiService
from app.services.path_security import PathSecurityService
from app.services.storage_service import StorageService


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()
    secrets = [
        s
        for s in (
            resolved_settings.gemini_api_key,
            resolved_settings.jwt_secret_key,
            resolved_settings.admin_password,
            resolved_settings.supabase_service_role_key,
        )
        if s
    ]
    setup_logging(resolved_settings.log_level, secrets=secrets)
    logger = get_logger(__name__)

    engine = create_db_engine(resolved_settings.resolved_database_url, echo=resolved_settings.debug)
    session_factory = create_session_factory(engine)
    path_security = PathSecurityService(resolved_settings)
    storage_service = StorageService(resolved_settings)

    is_prod = resolved_settings.app_env.lower() == "production"
    if is_prod:
        if not resolved_settings.cors_origins or any(
            origin == "*" for origin in resolved_settings.cors_origins
        ):
            raise RuntimeError(
                "CORS_ORIGINS must specify explicit origin(s) without '*' in production."
            )

    @asynccontextmanager
    async def lifespan(_app_instance: FastAPI) -> AsyncIterator[None]:
        _ = resolved_settings.resolved_jwt_secret
        path_security.ensure_default_workspace()
        init_db(engine, session_factory, settings=resolved_settings)
        logger.info(
            "%s v%s (%s) started | Gemini configured=%s | model=%s",
            resolved_settings.app_name,
            resolved_settings.app_version,
            resolved_settings.app_phase,
            resolved_settings.is_gemini_configured,
            resolved_settings.gemini_model,
        )
        yield
        engine.dispose()
        logger.info("%s shutting down.", resolved_settings.app_name)

    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        description="FIXMATE AI — AI-Based Software Bug Detection and Autonomous Code Repair",
        docs_url=None if is_prod else "/api/v1/docs",
        redoc_url=None if is_prod else "/api/v1/redoc",
        openapi_url=None if is_prod else "/api/v1/openapi.json",
        lifespan=lifespan,
    )

    application.state.settings = resolved_settings
    application.state.start_time = time.monotonic()
    application.state.db_engine = engine
    application.state.session_factory = session_factory
    application.state.gemini_service = GeminiService(resolved_settings)
    application.state.path_security = path_security
    application.state.storage_service = storage_service

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=["X-CSRF-Token"],
    )

    register_exception_handlers(application)
    application.include_router(api_v1_router)

    return application


app = create_app()
