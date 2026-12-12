"""Tests for basic API health endpoints."""

from fastapi.testclient import TestClient

from app.main import create_app


def test_get_health_returns_service_status() -> None:
    client = TestClient(create_app())

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "logsbee-email-service"}


def test_get_readiness_returns_service_status() -> None:
    client = TestClient(create_app())

    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"

