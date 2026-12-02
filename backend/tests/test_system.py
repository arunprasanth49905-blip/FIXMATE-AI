"""Tests for /api/v1/system endpoints, CORS, and error handling."""

from fastapi.testclient import TestClient


def test_system_info_endpoint(client: TestClient) -> None:
    response = client.get("/api/v1/system/info")
    assert response.status_code == 200

    data = response.json()
    assert data["app_name"] == "FIXMATE AI"
    assert data["api_version"] == "v1"
    assert data["database_engine"] == "sqlite"
    assert data["cors_origins"] == ["http://localhost:5173"]
    assert data["capabilities"]["gemini_diagnostics"] == "available"
    assert data["capabilities"]["bug_detection"] == "coming_soon"
    assert data["capabilities"]["autonomous_repair"] == "coming_soon"


def test_ai_status_without_api_key(client: TestClient) -> None:
    response = client.get("/api/v1/system/ai-status")
    assert response.status_code == 200

    data = response.json()
    assert data["provider"] == "google-gemini"
    assert data["sdk"] == "google-genai"
    assert data["sdk_available"] is True
    assert data["configured"] is False
    assert data["status"] == "not_configured"
    assert "GEMINI_API_KEY" in data["message"]


def test_ai_test_missing_api_key(client: TestClient) -> None:
    response = client.post("/api/v1/system/ai-test")
    assert response.status_code == 200

    data = response.json()
    assert data["success"] is False
    assert data["status"] == "not_configured"
    assert data["error_code"] == "API_KEY_MISSING"


def test_cors_allows_localhost_5173_and_rejects_other_origin(client: TestClient) -> None:
    allowed = client.options(
        "/api/v1/health",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"

    disallowed = client.options(
        "/api/v1/health",
        headers={
            "Origin": "http://evil.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert disallowed.headers.get("access-control-allow-origin") is None


def test_not_found_returns_structured_error(client: TestClient) -> None:
    response = client.get("/api/v1/nonexistent")
    assert response.status_code == 404

    data = response.json()
    assert data["success"] is False
    assert data["error"]["code"] == "HTTP_404"
    assert "timestamp" in data
