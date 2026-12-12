"""Configured email provider construction."""

from app.core.settings import Settings, get_settings
from app.providers.base import EmailProvider
from app.providers.brevo import BrevoProvider
from app.providers.mailjet import MailjetProvider
from app.providers.mock import MockEmailProvider
from app.providers.resend import ResendProvider
from app.providers.smtp import SmtpProvider


def create_email_provider(settings: Settings | None = None) -> EmailProvider:
    """Build the single configured provider without exposing credentials."""
    selected_settings = settings or get_settings()
    provider_name = selected_settings.email_provider
    if provider_name == "mock":
        return MockEmailProvider()
    if provider_name == "smtp":
        return SmtpProvider(
            host=selected_settings.smtp_host,
            port=selected_settings.smtp_port,
            username=selected_settings.smtp_username,
            password=selected_settings.smtp_password,
            security=selected_settings.smtp_security,
            timeout_seconds=selected_settings.email_provider_timeout_seconds,
            requests_per_second=selected_settings.email_provider_rate_limit_per_second,
        )
    if provider_name == "mailjet":
        if not selected_settings.mailjet_api_key or not selected_settings.mailjet_api_secret:
            raise ValueError("MAILJET_API_KEY and MAILJET_API_SECRET are required")
        return MailjetProvider(
            selected_settings.mailjet_api_key,
            selected_settings.mailjet_api_secret,
            timeout_seconds=selected_settings.email_provider_timeout_seconds,
            requests_per_second=selected_settings.email_provider_rate_limit_per_second,
        )
    if provider_name == "brevo":
        if not selected_settings.brevo_api_key:
            raise ValueError("BREVO_API_KEY is required")
        return BrevoProvider(
            selected_settings.brevo_api_key,
            timeout_seconds=selected_settings.email_provider_timeout_seconds,
            requests_per_second=selected_settings.email_provider_rate_limit_per_second,
        )
    if provider_name == "resend":
        if not selected_settings.resend_api_key:
            raise ValueError("RESEND_API_KEY is required")
        return ResendProvider(
            selected_settings.resend_api_key,
            timeout_seconds=selected_settings.email_provider_timeout_seconds,
            requests_per_second=selected_settings.email_provider_rate_limit_per_second,
        )
    raise ValueError(f"Unsupported email provider: {provider_name}")


def configured_provider_names(settings: Settings) -> tuple[str, ...]:
    backups = settings.email_failover_providers if settings.email_failover_enabled else []
    if settings.email_provider == "mock":
        return ("mock",)
    return tuple(
        dict.fromkeys([settings.email_provider, *(name for name in backups if name != "mock")])
    )


def create_email_providers(settings: Settings) -> tuple[EmailProvider, ...]:
    return tuple(
        create_email_provider(settings.model_copy(update={"email_provider": name}))
        for name in configured_provider_names(settings)
    )
