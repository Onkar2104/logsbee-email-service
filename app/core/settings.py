"""Validated application settings loaded from environment variables."""

import re
from functools import lru_cache
from os import environ
from typing import Annotated

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class Settings(BaseSettings):
    """Runtime configuration for the API and worker processes."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8-sig", extra="ignore", hide_input_in_errors=True
    )

    app_name: str = "LogsBee Email Service"
    app_environment: str = "development"
    app_host: str = "127.0.0.1"
    app_port: int = Field(default=8090, ge=1, le=65535)
    log_level: str = "INFO"
    performance_timing_enabled: bool = False
    database_url: str = "postgresql+psycopg://127.0.0.1:5432/logsbee_email"
    database_allow_render_private_tls: bool = False
    email_provider: str = "smtp"
    email_provider_timeout_seconds: float = Field(default=10.0, ge=0.1, le=120.0)
    email_provider_rate_limit_per_second: float = Field(default=5.0, gt=0, le=1000.0)
    email_failover_enabled: bool = False
    email_provider_failure_threshold: int = Field(default=5, ge=1, le=100)
    email_provider_cooldown_seconds: float = Field(default=60, ge=1, le=3600)
    email_failover_providers: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["mailjet", "brevo", "resend"]
    )
    email_embedded_worker_enabled: bool = False
    email_worker_concurrency: int = Field(default=5, ge=1, le=100)
    email_worker_poll_seconds: float = Field(default=1.0, ge=0.05, le=60)
    email_worker_lease_seconds: float = Field(default=90.0, ge=3, le=3600)
    email_worker_heartbeat_seconds: float = Field(default=10.0, ge=1, le=120)
    email_retry_initial_seconds: float = Field(default=5.0, gt=0, le=3600)
    email_retry_max_seconds: float = Field(default=300.0, gt=0, le=86400)
    email_max_retries: int = Field(default=3, ge=0, le=20)
    email_default_page_size: int = Field(default=10, ge=1, le=100)
    service_token_clock_tolerance_seconds: int = Field(default=30, ge=0, le=300)
    service_token_default_lifetime_seconds: int = Field(default=300, ge=60, le=3600)
    email_allowed_recipient_domains: Annotated[list[str], NoDecode] = Field(default_factory=list)
    smtp_host: str = "localhost"
    smtp_port: int = Field(default=1025, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_security: str = "none"
    smtp_from_email: str = "no-reply@example.test"
    smtp_from_name: str = "LogsBee"
    email_encryption_key: str = ""
    email_encryption_active_key_id: int = Field(default=1, ge=1, le=255)
    email_encryption_rotation_keys: str = ""
    email_index_key: str = ""
    email_log_retention_days: int = Field(default=90, ge=7, le=3650)
    email_maintenance_enabled: bool = False
    email_maintenance_batch_size: int = Field(default=500, ge=1, le=5000)
    email_api_max_body_bytes: int = Field(default=524288, ge=1024, le=10_485_760)
    service_request_limit_per_minute: int = Field(default=300, ge=1, le=100_000)
    mailjet_api_key: str = ""
    mailjet_api_secret: str = ""
    brevo_api_key: str = ""
    resend_api_key: str = ""
    resend_webhook_secret: str = ""
    brevo_webhook_token: str = ""
    mailjet_webhook_username: str = ""
    mailjet_webhook_password: str = ""
    logsbee_brand_name: str = "LogsBee"
    logsbee_brand_color: str = "#26428F"
    logsbee_brand_logo_url: str = ""
    docsbee_brand_name: str = "DocsBee"
    docsbee_brand_color: str = "#146451"
    docsbee_brand_logo_url: str = ""

    @field_validator("email_failover_providers", "email_allowed_recipient_domains", mode="before")
    @classmethod
    def parse_comma_separated_settings(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip().lower() for item in value.split(",") if item.strip()]
        return value

    @field_validator("email_provider")
    @classmethod
    def validate_email_provider(cls, value: str) -> str:
        supported_providers = {"mailjet", "brevo", "resend", "smtp", "mock"}
        normalized_value = value.lower().strip()
        if normalized_value not in supported_providers:
            raise ValueError(f"EMAIL_PROVIDER must be one of {sorted(supported_providers)}")
        return normalized_value

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR, or CRITICAL")
        return normalized

    @model_validator(mode="after")
    def validate_production(self) -> "Settings":
        if self.app_environment != "production":
            return self
        try:
            url = make_url(self.database_url)
        except (ArgumentError, ValueError):
            raise ValueError("Production requires a valid PostgreSQL URL") from None
        if (
            url.drivername != "postgresql+psycopg"
            or url.database != "logsbee_email"
            or not url.host
        ):
            raise ValueError("Production requires the logsbee_email database with verified TLS")
        if url.query.get("sslmode") != "verify-full":
            # Render's internal Postgres endpoint uses self-signed certificates. Require
            # explicit opt-in and constrain the exception to the short internal hostname.
            # Only accept sslmode itself: libpq query options can override host/db routing
            # or require an incompatible certificate store.
            if not (
                self.database_allow_render_private_tls
                and re.fullmatch(r"dpg-[a-z0-9]+-[a-z0-9]+", url.host)
                and url.port in (None, 5432)
                and url.query == {"sslmode": "require"}
                and not any(
                    environ.get(name) for name in ("PGHOSTADDR", "PGSERVICE", "PGSSLROOTCERT")
                )
                and environ.get("PGPORT", "5432") == "5432"
            ):
                raise ValueError(
                    "Production requires sslmode=verify-full unless "
                    "DATABASE_ALLOW_RENDER_PRIVATE_TLS is enabled with a Render internal "
                    "database URL using only sslmode=require and no libpq routing or CA overrides"
                )
        providers = {self.email_provider}
        if self.email_failover_enabled:
            providers.update(self.email_failover_providers)
        if not providers.issubset({"smtp", "mailjet", "brevo", "resend"}):
            raise ValueError("Production requires configured real email providers")
        if "smtp" in providers and (
            self.smtp_security not in {"starttls", "ssl"}
            or not self.smtp_host
            or not self.smtp_from_email
        ):
            raise ValueError("Production SMTP requires an SMTP host, sender and verified TLS")
        from app.core.payload_encryption import PayloadEncryption

        PayloadEncryption.from_settings(self)
        return self


@lru_cache
def get_settings() -> Settings:
    """Return a cached settings instance shared by application components."""
    environment = environ.get("APP_ENVIRONMENT", "development")
    if environment == "test":
        from app.database.local_database import load_local_database_url

        url = load_local_database_url("test", required=False)
        return Settings(
            _env_file=None,
            app_environment="test",
            database_url=(
                url.render_as_string(hide_password=False)
                if url
                else "postgresql+psycopg://127.0.0.1:5432/logsbee_email_test"
            ),
            email_provider="mock",
            email_failover_enabled=False,
            email_embedded_worker_enabled=False,
        )
    if environment not in {"development", "production"}:
        raise ValueError("APP_ENVIRONMENT must be development, test, or production")
    return Settings(_env_file=(".env", f"env/.env.{environment}"), app_environment=environment)
