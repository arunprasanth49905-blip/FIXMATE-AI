"""Tests for the /api/v1/health endpoint."""

from fastapi.testclient import TestClient


def test_health_endpoint_returns_healthy(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200

    data = response.json()
    assert data["status"] == "healthy"
    assert data["service"] == "FIXMATE AI"
    assert data["version"] == "0.1.0"
    assert data["phase"] == "Phase 1 - Foundation"
    assert isinstance(data["uptime_seconds"], (int, float))
    assert data["uptime_seconds"] >= 0
    assert data["database"]["status"] == "connected"
    assert data["database"]["engine"] == "sqlite"
    assert data["database"]["sqlite_version"]
