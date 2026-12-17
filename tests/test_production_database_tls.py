"""Production TLS policy tests; no network connections or live credentials."""

from pathlib import Path

import pytest
from psycopg.conninfo import conninfo_to_dict
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from app.core.settings import Settings, get_settings

INTERNAL_URL = "postgresql+psycopg://email:fake-password@dpg-example123-a/logsbee_email"
EXTERNAL_URL = "postgresql+psycopg://email:fake-password@database.example.test/logsbee_email"
TEST_KEY = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="


@pytest.fixture(autouse=True)
def clean_tls_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "DATABASE_ALLOW_RENDER_PRIVATE_TLS",
        "PGHOSTADDR",
        "PGSERVICE",
        "PGSSLROOTCERT",
        "PGPORT",
    ):
        monkeypatch.delenv(name, raising=False)


def production_settings(url: str, **overrides: object) -> Settings:
    values = {
        "app_environment": "production",
        "database_url": url,
        "email_provider": "mailjet",
        "email_encryption_key": TEST_KEY,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


@pytest.mark.parametrize("url", [INTERNAL_URL, EXTERNAL_URL])
def test_verified_tls_remains_default(url: str) -> None:
    settings = production_settings(f"{url}?sslmode=verify-full&sslrootcert=system")
    assert settings.database_allow_render_private_tls is False


def test_private_tls_requires_explicit_opt_in() -> None:
    with pytest.raises(ValidationError, match="DATABASE_ALLOW_RENDER_PRIVATE_TLS") as error:
        production_settings(f"{INTERNAL_URL}?sslmode=require")
    assert "fake-password" not in str(error.value)


@pytest.mark.parametrize("port", ["", ":5432"])
def test_render_private_tls_preserves_required_encryption(port: str) -> None:
    url = f"{INTERNAL_URL.replace('/logsbee_email', port + '/logsbee_email')}?sslmode=require"
    settings = production_settings(url, database_allow_render_private_tls=True)
    assert settings.database_url == url
    # The worker's LISTEN connection converts the SQLAlchemy URL into a libpq URI.
    worker_url = make_url(settings.database_url).set(drivername="postgresql")
    conninfo = conninfo_to_dict(worker_url.render_as_string(hide_password=False))
    assert conninfo["host"] == "dpg-example123-a"
    assert conninfo["dbname"] == "logsbee_email"
    assert conninfo["sslmode"] == "require"


@pytest.mark.parametrize("opt_in", [False, True])
@pytest.mark.parametrize("mode", [None, "disable", "allow", "prefer", "verify-ca"])
def test_production_rejects_missing_or_weaker_tls(mode: str | None, opt_in: bool) -> None:
    url = INTERNAL_URL if mode is None else f"{INTERNAL_URL}?sslmode={mode}"
    with pytest.raises(ValidationError, match="sslmode=verify-full"):
        production_settings(url, database_allow_render_private_tls=opt_in)


@pytest.mark.parametrize(
    "host",
    [
        "database.example.test",
        "dpg-example123-a.virginia-postgres.render.com",
        "dpg-example123-a.example.test",
        "10.30.31.30",
        "127.0.0.1",
        "localhost",
        "dpg-example123-a,public.example.test",
        "dpg-example123-a:5433",
    ],
)
def test_private_exception_rejects_other_endpoints(host: str) -> None:
    url = f"postgresql+psycopg://email:fake-password@{host}/logsbee_email?sslmode=require"
    with pytest.raises(ValidationError, match="sslmode=verify-full"):
        production_settings(url, database_allow_render_private_tls=True)


@pytest.mark.parametrize(
    "query",
    [
        "sslmode=require&sslmode=disable",
        "sslmode=require&sslmode=verify-full",
        "sslmode=require&host=public.example.test",
        "sslmode=require&hostaddr=203.0.113.1",
        "sslmode=require&dbname=unrelated",
        "sslmode=require&service=other",
        "sslmode=require&port=5433",
        "sslmode=require&sslrootcert=system",
        "sslmode=require&sslrootcert=/tmp/ca.pem",
    ],
)
def test_private_exception_rejects_query_overrides(query: str) -> None:
    with pytest.raises(ValidationError, match="sslmode=verify-full"):
        production_settings(f"{INTERNAL_URL}?{query}", database_allow_render_private_tls=True)


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("PGHOSTADDR", "203.0.113.1"),
        ("PGSERVICE", "other"),
        ("PGSSLROOTCERT", "system"),
        ("PGPORT", "5433"),
    ],
)
def test_private_exception_rejects_libpq_environment_overrides(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    monkeypatch.setenv(variable, value)
    with pytest.raises(ValidationError, match="sslmode=verify-full"):
        production_settings(
            f"{INTERNAL_URL}?sslmode=require", database_allow_render_private_tls=True
        )


@pytest.mark.parametrize(
    "url",
    [
        INTERNAL_URL.replace("logsbee_email", "unrelated"),
        INTERNAL_URL.replace("postgresql+psycopg", "postgresql+asyncpg"),
        "postgresql+psycopg:///logsbee_email",
    ],
)
def test_private_exception_does_not_bypass_database_identity(url: str) -> None:
    with pytest.raises(ValidationError, match="logsbee_email database"):
        production_settings(f"{url}?sslmode=require", database_allow_render_private_tls=True)


@pytest.mark.parametrize("query", ["sslmode=verify-full", "sslmode=verify-full&sslrootcert=system"])
def test_opt_in_does_not_downgrade_verified_external_tls(query: str) -> None:
    url = f"{EXTERNAL_URL}?{query}"
    assert production_settings(url, database_allow_render_private_tls=True).database_url == url


def test_render_private_tls_does_not_bypass_other_production_security() -> None:
    url = f"{INTERNAL_URL}?sslmode=require"
    with pytest.raises(ValidationError, match="real email providers"):
        production_settings(url, database_allow_render_private_tls=True, email_provider="mock")
    with pytest.raises(ValidationError, match="active email encryption key"):
        production_settings(url, database_allow_render_private_tls=True, email_encryption_key="")


def test_render_environment_flag_is_loaded(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("APP_ENVIRONMENT", "production")
    monkeypatch.setenv("DATABASE_URL", f"{INTERNAL_URL}?sslmode=require")
    monkeypatch.setenv("DATABASE_ALLOW_RENDER_PRIVATE_TLS", "true")
    monkeypatch.setenv("EMAIL_PROVIDER", "mailjet")
    monkeypatch.setenv("EMAIL_ENCRYPTION_KEY", TEST_KEY)
    get_settings.cache_clear()
    try:
        assert get_settings().database_allow_render_private_tls
        assert get_settings().database_url.endswith("?sslmode=require")
    finally:
        get_settings.cache_clear()
