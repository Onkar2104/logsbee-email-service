"""Tests for basic API health endpoints."""

from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from app.database.session import get_database_session
from app.main import create_app


def test_get_health_returns_service_status() -> None:
    client = TestClient(create_app())

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "logsbee-email-service"}


def test_get_readiness_returns_service_status() -> None:
    app = create_app()
    app.dependency_overrides[get_database_session] = lambda: AsyncMock(
        scalar=AsyncMock(return_value="queued_emails")
    )
    client = TestClient(app)

    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.headers["x-request-id"]


def test_readiness_reports_missing_migration() -> None:
    app = create_app()
    app.dependency_overrides[get_database_session] = lambda: AsyncMock(
        scalar=AsyncMock(return_value=None)
    )
    with TestClient(app) as client:
        response = client.get("/ready")
    assert response.status_code == 503
