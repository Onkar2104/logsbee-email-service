"""Validated application settings loaded from environment variables."""

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the API and worker processes."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "LogsBee Email Service"
    app_environment: str = "development"
    app_host: str = "127.0.0.1"
    app_port: int = Field(default=8090, ge=1, le=65535)
    log_level: str = "INFO"
    database_url: str = "postgresql+psycopg://logsbee_email:change-me@localhost:5432/logsbee_email"
    email_provider: str = "smtp"
    email_provider_timeout_seconds: float = Field(default=10.0, ge=0.1, le=120.0)
    email_provider_rate_limit_per_second: float = Field(default=5.0, gt=0, le=1000.0)
    email_failover_enabled: bool = False
    email_failover_providers: list[str] = Field(
        default_factory=lambda: ["mailjet", "brevo", "resend"]
    )
    email_worker_concurrency: int = Field(default=5, ge=1, le=100)
    email_max_retries: int = Field(default=3, ge=0, le=20)
    email_default_page_size: int = Field(default=10, ge=1, le=100)
    service_token_clock_tolerance_seconds: int = Field(default=30, ge=0, le=300)
    service_token_default_lifetime_seconds: int = Field(default=300, ge=60, le=3600)
    email_allowed_recipient_domains: list[str] = Field(default_factory=list)
    smtp_host: str = "localhost"
    smtp_port: int = Field(default=1025, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_security: str = "none"
    smtp_from_email: str = "no-reply@example.test"
    smtp_from_name: str = "LogsBee"
    email_encryption_key: str = ""
    mailjet_api_key: str = ""
    mailjet_api_secret: str = ""
    brevo_api_key: str = ""
    resend_api_key: str = ""

    @field_validator("email_provider")
    @classmethod
    def validate_email_provider(cls, value: str) -> str:
        supported_providers = {"mailjet", "brevo", "resend", "smtp", "mock"}
        normalized_value = value.lower().strip()
        if normalized_value not in supported_providers:
            raise ValueError(f"EMAIL_PROVIDER must be one of {sorted(supported_providers)}")
        return normalized_value


@lru_cache
def get_settings() -> Settings:
    """Return a cached settings instance shared by application components."""
    return Settings()

