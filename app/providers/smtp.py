"""SMTP provider for Gmail, custom servers, and local Mailpit."""

import asyncio
import smtplib
import ssl
from base64 import b64decode
from email.message import EmailMessage
from threading import Lock

from app.core.delivery_failures import EmailFailureCode
from app.core.observability import log_event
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
        if username and security == "none":
            raise ValueError("SMTP authentication requires STARTTLS or SSL")
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.security = security
        self.timeout_seconds = timeout_seconds
        self._rate_limiter = ProviderRateLimiter(requests_per_second)
        self._idle_connections: list[smtplib.SMTP] = []
        self._pool_lock = Lock()
        self._closed = False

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
        if attachment := email_content.attachment:
            message.add_attachment(
                b64decode(attachment.content_base64),
                maintype="application",
                subtype="pdf",
                filename=attachment.filename,
            )

        try:
            await self._rate_limiter.wait_for_permit()
            email_content.ensure_delivery_window()
            await asyncio.to_thread(self._send_blocking, message, email_content)
        except smtplib.SMTPRecipientsRefused as error:
            failure_kind = (
                ProviderFailureKind.RETRYABLE
                if error.recipients
                and all(400 <= reply[0] < 500 for reply in error.recipients.values())
                else ProviderFailureKind.PERMANENT
            )
            codes = {reply[0] for reply in error.recipients.values()}
            raise EmailProviderError(
                "SMTP rejected recipients",
                failure_kind,
                code=EmailFailureCode.PROVIDER_RECIPIENT_REJECTED,
                provider_code=str(codes.pop()) if len(codes) == 1 else None,
            ) from None
        except smtplib.SMTPResponseException as error:
            failure_kind = (
                ProviderFailureKind.RETRYABLE
                if 400 <= error.smtp_code < 500
                else ProviderFailureKind.PERMANENT
            )
            raise EmailProviderError(
                "SMTP server rejected the message",
                failure_kind,
                code=EmailFailureCode.PROVIDER_SMTP_ERROR,
                provider_code=str(error.smtp_code),
            ) from error
        except (smtplib.SMTPException, OSError) as error:
            raise EmailProviderError(
                "SMTP connection ended without a delivery result; outcome is ambiguous",
                ProviderFailureKind.AMBIGUOUS,
                code=(
                    EmailFailureCode.PROVIDER_TIMEOUT
                    if isinstance(error, TimeoutError)
                    else EmailFailureCode.PROVIDER_NETWORK_ERROR
                ),
            ) from error
        return EmailDeliveryResult(provider_name=self.provider_name, provider_message_id=None)

    def _send_blocking(self, message: EmailMessage, email_content: EmailContent) -> None:
        """Perform synchronous SMTP operations in a worker thread."""
        connection = self._checkout_connection()
        try:
            email_content.ensure_delivery_window()
            connection.send_message(message, from_addr=email_content.sender_email)
        except BaseException:
            connection.close()
            raise
        with self._pool_lock:
            if not self._closed and len(self._idle_connections) < 5:
                self._idle_connections.append(connection)
                return
        connection.close()

    def _checkout_connection(self) -> smtplib.SMTP:
        with self._pool_lock:
            idle = self._idle_connections.pop() if self._idle_connections else None
        if idle is not None:
            try:
                if idle.noop()[0] == 250:
                    return idle
            except (smtplib.SMTPException, OSError):
                pass
            idle.close()
        return self._connect()

    def _connect(self) -> smtplib.SMTP:
        connection: smtplib.SMTP | None = None
        stage = "connect"
        try:
            if self.security == "ssl":
                connection = smtplib.SMTP_SSL(
                    self.host,
                    self.port,
                    timeout=self.timeout_seconds,
                    context=ssl.create_default_context(),
                )
            else:
                connection = smtplib.SMTP(self.host, self.port, timeout=self.timeout_seconds)
            if self.security == "starttls":
                stage = "starttls"
                connection.starttls(context=ssl.create_default_context())
            if self.username:
                stage = "greeting"
                connection.ehlo_or_helo_if_needed()
                stage = "authentication"
                connection.login(self.username, self.password)
        except BaseException as error:
            if connection is not None:
                connection.close()
            if isinstance(error, (OSError, UnicodeEncodeError)):
                raise self._setup_failure(stage, error) from None
            raise
        return connection

    @staticmethod
    def _setup_failure(stage: str, error: OSError | UnicodeEncodeError) -> EmailProviderError:
        """Classify a failure before SMTP message submission can begin."""
        details: dict[str, str | int] = {"stage": stage, "error_type": type(error).__name__}
        kind = ProviderFailureKind.RETRYABLE
        code = EmailFailureCode.PROVIDER_NETWORK_ERROR
        if isinstance(error, TimeoutError):
            code = EmailFailureCode.PROVIDER_TIMEOUT
        elif isinstance(error, smtplib.SMTPResponseException):
            details["smtp_code"] = error.smtp_code
            code = (
                EmailFailureCode.PROVIDER_AUTHENTICATION_FAILED
                if stage == "authentication"
                else EmailFailureCode.PROVIDER_SMTP_ERROR
            )
            if not 400 <= error.smtp_code < 500:
                kind = ProviderFailureKind.PERMANENT
        elif isinstance(
            error, (ssl.SSLCertVerificationError, smtplib.SMTPNotSupportedError, UnicodeEncodeError)
        ):
            kind = ProviderFailureKind.PERMANENT
            if stage == "authentication":
                code = EmailFailureCode.PROVIDER_AUTHENTICATION_FAILED
        log_event("smtp_setup_failed", failure_kind=kind.value, **details)
        return EmailProviderError(
            f"SMTP setup failed during {stage}",
            kind,
            code=code,
            provider_code=str(error.smtp_code)
            if isinstance(error, smtplib.SMTPResponseException)
            else None,
        )

    async def close(self) -> None:
        with self._pool_lock:
            self._closed = True
            idle, self._idle_connections = self._idle_connections, []
        for connection in idle:
            await asyncio.to_thread(connection.close)
