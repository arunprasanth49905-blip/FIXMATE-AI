"""Unit and integration tests for GeminiService error handling and secret redaction."""

from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient
from tests.conftest import TEST_ADMIN_PASSWORD, login_test_client

from app.core.config import Settings
from app.main import create_app
from app.services.gemini_service import GeminiService


@pytest.mark.asyncio
async def test_gemini_missing_key(unconfigured_settings: Settings) -> None:
    service = GeminiService(unconfigured_settings)
    result = await service.test_connection()
    assert result.success is False
    assert result.status == "not_configured"
    assert result.error_code == "API_KEY_MISSING"


@pytest.mark.asyncio
async def test_gemini_invalid_key_error_handling(configured_settings: Settings) -> None:
    service = GeminiService(configured_settings)
    with patch.object(
        service,
        "_execute_sync_test",
        side_effect=RuntimeError("401 API_KEY_INVALID for key AIzaFakeTestKeyValue1234567890"),
    ):
        result = await service.test_connection()

    assert result.success is False
    assert result.status == "invalid_key"
    assert result.error_code == "INVALID_API_KEY"
    assert "AIzaFakeTestKeyValue1234567890" not in result.message


@pytest.mark.asyncio
async def test_gemini_unavailable_model_error_handling(configured_settings: Settings) -> None:
    service = GeminiService(configured_settings)
    with patch.object(
        service,
        "_execute_sync_test",
        side_effect=RuntimeError("404 NOT_FOUND: model gemini-2.5-flash is not found"),
    ):
        result = await service.test_connection()

    assert result.success is False
    assert result.status == "model_unavailable"
    assert result.error_code == "MODEL_UNAVAILABLE"


@pytest.mark.asyncio
async def test_gemini_quota_exceeded_error_handling(configured_settings: Settings) -> None:
    service = GeminiService(configured_settings)
    with patch.object(
        service,
        "_execute_sync_test",
        side_effect=RuntimeError("429 RESOURCE_EXHAUSTED: Quota exceeded"),
    ):
        result = await service.test_connection()

    assert result.success is False
    assert result.status == "quota_exceeded"
    assert result.error_code == "QUOTA_EXCEEDED"


@pytest.mark.asyncio
async def test_gemini_timeout_error_handling(configured_settings: Settings) -> None:
    service = GeminiService(configured_settings)
    with patch.object(
        service,
        "_execute_sync_test",
        side_effect=TimeoutError("Request deadline exceeded"),
    ):
        result = await service.test_connection()

    assert result.success is False
    assert result.status == "timeout"
    assert result.error_code == "TIMEOUT"


@pytest.mark.asyncio
async def test_gemini_network_error_handling(configured_settings: Settings) -> None:
    service = GeminiService(configured_settings)
    with patch.object(
        service,
        "_execute_sync_test",
        side_effect=ConnectionError("DNS resolution failed"),
    ):
        result = await service.test_connection()

    assert result.success is False
    assert result.status == "network_error"
    assert result.error_code == "NETWORK_ERROR"


def test_gemini_test_endpoint_success_and_no_secret_leak(configured_settings: Settings) -> None:
    app = create_app(configured_settings)
    with TestClient(app) as client:
        login_test_client(client)
        with patch.object(app.state.gemini_service, "_execute_sync_test", return_value="OK"):
            response = client.post("/api/v1/system/ai-test")

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["status"] == "connected"
        assert data["response_preview"] == "OK"
        assert "AIzaFakeTestKeyValue1234567890" not in response.text

        status_resp = client.get("/api/v1/system/ai-status")
        assert status_resp.status_code == 200
        status_data = status_resp.json()
        assert status_data["configured"] is True
        assert status_data["last_test_success"] is True
        assert "AIzaFakeTestKeyValue1234567890" not in status_resp.text
