"""Dedicated Google Gemini integration service using the official google-genai SDK."""

import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Optional

from app.core.config import Settings
from app.core.logging import get_logger
from app.schemas.system import AIStatusResponse, AITestResponse

logger = get_logger(__name__)

try:
    from google import genai
    from google.genai import errors as genai_errors
    from google.genai import types as genai_types

    GENAI_SDK_AVAILABLE = True
except ImportError:  # pragma: no cover - defensive fallback
    genai = None  # type: ignore[assignment]
    genai_errors = None  # type: ignore[assignment]
    genai_types = None  # type: ignore[assignment]
    GENAI_SDK_AVAILABLE = False


class GeminiService:
    """Manages Gemini configuration status and explicit connectivity tests."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._last_tested_at: Optional[str] = None
        self._last_test_success: Optional[bool] = None
        self._last_test_error_code: Optional[str] = None

    def get_status(self) -> AIStatusResponse:
        """Return current Gemini configuration status without making external API calls."""
        configured = self._settings.is_gemini_configured
        if not GENAI_SDK_AVAILABLE:
            message = "Official google-genai SDK is not installed."
        elif configured:
            message = f"Gemini API key is configured for model '{self._settings.gemini_model}'. Run a test to verify live connectivity."
        else:
            message = "Gemini API key is not configured. Set GEMINI_API_KEY in backend/.env to enable AI connectivity."

        return AIStatusResponse(
            sdk_available=GENAI_SDK_AVAILABLE,
            configured=configured,
            model=self._settings.gemini_model,
            status="configured" if configured else "not_configured",
            message=message,
            last_tested_at=self._last_tested_at,
            last_test_success=self._last_test_success,
            last_test_error_code=self._last_test_error_code,
        )

    def _sanitize_error_message(self, raw_message: str) -> str:
        """Ensure no API key or sensitive token appears in returned messages."""
        api_key = self._settings.gemini_api_key.strip()
        sanitized = raw_message
        if api_key:
            sanitized = sanitized.replace(api_key, "[REDACTED]")
        return sanitized

    def _record_test_result(self, tested_at: str, success: bool, error_code: Optional[str]) -> None:
        self._last_tested_at = tested_at
        self._last_test_success = success
        self._last_test_error_code = error_code

    def _classify_api_error(self, exc: Exception) -> tuple[str, str, str]:
        """Map SDK/network exceptions into structured status, error_code, and user-safe message."""
        raw = self._sanitize_error_message(str(exc)).lower()
        status_code: Optional[int] = getattr(exc, "code", None) or getattr(exc, "status_code", None)

        if isinstance(exc, (TimeoutError, asyncio.TimeoutError)) or "timeout" in raw or "deadline" in raw:
            return (
                "timeout",
                "TIMEOUT",
                f"Gemini API request timed out after {self._settings.gemini_timeout_seconds}s.",
            )

        if status_code in (401, 403) or "api_key_invalid" in raw or "invalid api key" in raw or "permission_denied" in raw or "api key not valid" in raw:
            return (
                "invalid_key",
                "INVALID_API_KEY",
                "Gemini API key was rejected by Google AI. Verify GEMINI_API_KEY in backend/.env.",
            )

        if status_code == 404 or "not_found" in raw or "model" in raw and ("not found" in raw or "not supported" in raw or "unavailable" in raw):
            return (
                "model_unavailable",
                "MODEL_UNAVAILABLE",
                f"Configured model '{self._settings.gemini_model}' is unavailable or not supported for this key.",
            )

        if status_code == 429 or "resource_exhausted" in raw or "quota" in raw or "rate limit" in raw:
            return (
                "quota_exceeded",
                "QUOTA_EXCEEDED",
                "Gemini API quota or rate limit exceeded. Check your Google AI quota and billing.",
            )

        if isinstance(exc, (ConnectionError, OSError)) or "connect" in raw or "dns" in raw or "network" in raw or "name or service not known" in raw:
            return (
                "network_error",
                "NETWORK_ERROR",
                "Network error while reaching Google Gemini API. Check internet connectivity.",
            )

        return (
            "error",
            "GEMINI_API_ERROR",
            "Gemini connectivity test failed due to an upstream API error.",
        )

    def _execute_sync_test(self) -> str:
        """Perform synchronous generate_content health check via google-genai SDK."""
        client = genai.Client(api_key=self._settings.gemini_api_key.strip())
        config = genai_types.GenerateContentConfig(
            max_output_tokens=16,
            temperature=0.0,
        )
        response = client.models.generate_content(
            model=self._settings.gemini_model,
            contents="Reply with OK.",
            config=config,
        )
        text = getattr(response, "text", None) or ""
        return text.strip()

    async def test_connection(self) -> AITestResponse:
        """Explicitly test live Gemini API connectivity on user request."""
        tested_at = datetime.now(timezone.utc).isoformat()
        model = self._settings.gemini_model

        if not GENAI_SDK_AVAILABLE:
            self._record_test_result(tested_at, False, "SDK_NOT_INSTALLED")
            return AITestResponse(
                success=False,
                model=model,
                status="error",
                error_code="SDK_NOT_INSTALLED",
                message="Official google-genai SDK is not installed.",
                tested_at=tested_at,
            )

        if not self._settings.is_gemini_configured:
            self._record_test_result(tested_at, False, "API_KEY_MISSING")
            return AITestResponse(
                success=False,
                model=model,
                status="not_configured",
                error_code="API_KEY_MISSING",
                message="GEMINI_API_KEY is not configured in backend environment variables.",
                tested_at=tested_at,
            )

        started = time.perf_counter()
        try:
            preview = await asyncio.wait_for(
                asyncio.to_thread(self._execute_sync_test),
                timeout=float(self._settings.gemini_timeout_seconds),
            )
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            self._record_test_result(tested_at, True, None)
            logger.info("Gemini connectivity test succeeded for model %s in %.2fms", model, latency_ms)
            return AITestResponse(
                success=True,
                model=model,
                status="connected",
                message=f"Successfully connected to Gemini model '{model}'.",
                latency_ms=latency_ms,
                response_preview=preview[:64] if preview else "OK",
                tested_at=tested_at,
            )
        except Exception as exc:
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            status, error_code, message = self._classify_api_error(exc)
            self._record_test_result(tested_at, False, error_code)
            logger.warning(
                "Gemini connectivity test failed [%s] for model %s: %s",
                error_code,
                model,
                self._sanitize_error_message(str(exc)),
            )
            return AITestResponse(
                success=False,
                model=model,
                status=status,  # type: ignore[arg-type]
                error_code=error_code,
                message=message,
                latency_ms=latency_ms,
                tested_at=tested_at,
            )
