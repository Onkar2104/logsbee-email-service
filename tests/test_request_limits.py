"""Bound request bytes before parsing email submissions."""

from fastapi.testclient import TestClient

from app.core.settings import get_settings
from app.main import create_app


def test_oversized_email_request_returns_typed_error() -> None:
    with TestClient(create_app()) as client:
        result = client.post(
            "/api/v1/emails/bulk", content=b" " * (get_settings().email_api_max_body_bytes + 1)
        )
    assert result.status_code == 413
    assert result.json()["code"] == "INVALID_REQUEST"
