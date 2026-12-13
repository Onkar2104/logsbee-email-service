"""Tests for fail-closed local database configuration."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from app.core.settings import Settings, get_settings
from app.database.local_database import load_local_database_url
from app.jobs import email_maintenance


@pytest.mark.parametrize(
    "unsafe_url",
    [
        "postgresql+psycopg://127.0.0.1:5432/logsbee_email",
        "postgresql+psycopg://127.0.0.1:5432/unrelated",
        "postgresql+psycopg://example.test:5432/logsbee_email_test",
        "postgresql+psycopg://127.0.0.1:5432/logsbee_email_test?dbname=logsbee_email",
    ],
)
def test_local_test_configuration_rejects_other_databases(
    monkeypatch: pytest.MonkeyPatch, unsafe_url: str
) -> None:
    monkeypatch.setenv("TEST_DATABASE_URL", unsafe_url)
    with pytest.raises(ValueError, match="must target local logsbee_email_test"):
        load_local_database_url("test")


def test_test_environment_uses_test_url_and_mock_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://127.0.0.1:5432/logsbee_email")
    monkeypatch.setenv(
        "TEST_DATABASE_URL", "postgresql+psycopg://127.0.0.1:5432/logsbee_email_test"
    )
    monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
    get_settings.cache_clear()
    try:
        settings = get_settings()
        assert settings.database_url.endswith("/logsbee_email_test")
        assert settings.email_provider == "mock"
    finally:
        get_settings.cache_clear()


def test_documented_comma_separated_settings_load(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMAIL_FAILOVER_PROVIDERS", " mailjet,brevo,resend ")
    monkeypatch.setenv("EMAIL_ALLOWED_RECIPIENT_DOMAINS", "")
    settings = Settings(_env_file=None)
    assert settings.email_failover_providers == ["mailjet", "brevo", "resend"]
    assert settings.email_allowed_recipient_domains == []


def test_dotenv_cannot_change_the_selected_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("APP_ENVIRONMENT")
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("APP_ENVIRONMENT=test\n", encoding="utf-8")
    get_settings.cache_clear()
    try:
        assert get_settings().app_environment == "development"
    finally:
        get_settings.cache_clear()


async def test_production_maintenance_uses_the_selected_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = "postgresql+psycopg://email.example.test/logsbee_email?sslmode=verify-full"
    settings = Settings(
        _env_file=None,
        app_environment="production",
        database_url=database_url,
        email_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        smtp_security="starttls",
    )
    create_engine = Mock(side_effect=RuntimeError("stop before connecting"))
    monkeypatch.setattr(email_maintenance, "get_settings", lambda: settings)
    monkeypatch.setattr(email_maintenance, "create_async_engine", create_engine)
    monkeypatch.setattr("sys.argv", ["email_maintenance", "cleanup"])

    with pytest.raises(RuntimeError, match="stop before connecting"):
        await email_maintenance.main()

    assert create_engine.call_args.args == (database_url,)
