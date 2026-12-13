"""Configured email provider construction."""

from app.core.settings import Settings, get_settings
from app.providers.base import EmailProvider
from app.providers.brevo import BrevoProvider
from app.providers.mailjet import MailjetProvider
from app.providers.mock import MockEmailProvider
from app.providers.resend import ResendProvider
from app.providers.smtp import SmtpProvider


def _has_api_credentials(settings: Settings, provider_name: str) -> bool:
    if provider_name == "mailjet":
        return bool(settings.mailjet_api_key.strip() and settings.mailjet_api_secret.strip())
    if provider_name == "brevo":
        return bool(settings.brevo_api_key.strip())
    if provider_name == "resend":
        return bool(settings.resend_api_key.strip())
    return True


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
        if not _has_api_credentials(selected_settings, provider_name):
            raise ValueError("MAILJET_API_KEY and MAILJET_API_SECRET are required")
        return MailjetProvider(
            selected_settings.mailjet_api_key,
            selected_settings.mailjet_api_secret,
            timeout_seconds=selected_settings.email_provider_timeout_seconds,
            requests_per_second=selected_settings.email_provider_rate_limit_per_second,
        )
    if provider_name == "brevo":
        if not _has_api_credentials(selected_settings, provider_name):
            raise ValueError("BREVO_API_KEY is required")
        return BrevoProvider(
            selected_settings.brevo_api_key,
            timeout_seconds=selected_settings.email_provider_timeout_seconds,
            requests_per_second=selected_settings.email_provider_rate_limit_per_second,
        )
    if provider_name == "resend":
        if not _has_api_credentials(selected_settings, provider_name):
            raise ValueError("RESEND_API_KEY is required")
        return ResendProvider(
            selected_settings.resend_api_key,
            timeout_seconds=selected_settings.email_provider_timeout_seconds,
            requests_per_second=selected_settings.email_provider_rate_limit_per_second,
        )
    raise ValueError(f"Unsupported email provider: {provider_name}")


def configured_provider_names(settings: Settings) -> tuple[str, ...]:
    primary = settings.email_provider
    if not settings.email_failover_enabled or primary == "mock":
        return (primary,)
    backups = (
        name
        for name in settings.email_failover_providers
        if name != "mock" and _has_api_credentials(settings, name)
    )
    return tuple(dict.fromkeys((primary, *backups)))


def create_email_providers(settings: Settings) -> tuple[EmailProvider, ...]:
    return tuple(
        create_email_provider(settings.model_copy(update={"email_provider": name}))
        for name in configured_provider_names(settings)
    )
