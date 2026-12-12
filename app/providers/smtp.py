"""SMTP provider for Gmail, custom servers, and local Mailpit."""

import asyncio
import smtplib
from email.message import EmailMessage

from app.providers.base import (
    EmailContent,
    EmailDeliveryResult,
    EmailProvider,
    EmailProviderError,
    ProviderFailureKind,
)
from app.providers.rate_limit import ProviderRateLimiter


class SmtpProvider(EmailProvider):
    """Send email through an SMTP server without blocking the event loop."""

    provider_name = "smtp"

    def __init__(
        self,
        *,
        host: str,
        port: int,
        username: str,
        password: str,
        security: str,
        timeout_seconds: float,
        requests_per_second: float = 5.0,
    ) -> None:
        if security not in {"none", "starttls", "ssl"}:
            raise ValueError("SMTP_SECURITY must be none, starttls, or ssl")
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.security = security
        self.timeout_seconds = timeout_seconds
        self._rate_limiter = ProviderRateLimiter(requests_per_second)

    async def send_email(self, email_content: EmailContent) -> EmailDeliveryResult:
        message = EmailMessage()
        message["From"] = f"{email_content.sender_name} <{email_content.sender_email}>"
        message["To"] = ", ".join(email_content.recipients)
        message["Subject"] = email_content.subject
        if email_content.reply_to:
            message["Reply-To"] = email_content.reply_to
        if email_content.text_body:
            message.set_content(email_content.text_body)
        if email_content.html_body:
            message.add_alternative(email_content.html_body, subtype="html")

        try:
            await self._rate_limiter.wait_for_permit()
            await asyncio.to_thread(self._send_blocking, message, email_content.sender_email)
        except smtplib.SMTPAuthenticationError as error:
            raise EmailProviderError(
                "SMTP authentication failed", ProviderFailureKind.PERMANENT
            ) from error
        except smtplib.SMTPRecipientsRefused as error:
            raise EmailProviderError(
                "SMTP rejected recipients", ProviderFailureKind.PERMANENT
            ) from error
        except smtplib.SMTPResponseException as error:
            failure_kind = (
                ProviderFailureKind.RETRYABLE
                if 400 <= error.smtp_code < 500
                else ProviderFailureKind.PERMANENT
            )
            raise EmailProviderError("SMTP server rejected the message", failure_kind) from error
        except (smtplib.SMTPServerDisconnected, TimeoutError) as error:
            raise EmailProviderError(
                "SMTP connection ended without a delivery result; outcome is ambiguous",
                ProviderFailureKind.AMBIGUOUS,
            ) from error
        return EmailDeliveryResult(provider_name=self.provider_name, provider_message_id=None)

    def _send_blocking(self, message: EmailMessage, sender_email: str) -> None:
        """Perform synchronous SMTP operations in a worker thread."""
        smtp_connection_class = smtplib.SMTP_SSL if self.security == "ssl" else smtplib.SMTP
        with smtp_connection_class(
            self.host,
            self.port,
            timeout=self.timeout_seconds,
        ) as connection:
            if self.security == "starttls":
                connection.starttls()
            if self.username:
                connection.login(self.username, self.password)
            connection.send_message(message, from_addr=sender_email)
