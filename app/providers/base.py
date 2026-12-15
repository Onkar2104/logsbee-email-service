"""Shared email delivery types and provider interface."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from app.core.delivery_failures import DeliveryFailure, EmailFailureCode
from app.core.delivery_failures import ProviderFailureKind as ProviderFailureKind


@dataclass(frozen=True)
class PdfAttachment:
    """A validated PDF already encoded for HTTP email providers."""

    filename: str
    content_base64: str = field(repr=False)


@dataclass(frozen=True)
class EmailContent:
    """Rendered email content passed to a provider."""

    recipients: tuple[str, ...]
    subject: str
    sender_email: str
    sender_name: str
    html_body: str | None = None
    text_body: str | None = None
    reply_to: str | None = None
    expires_at: datetime | None = None
    attempt_id: UUID | None = None
    attachment: PdfAttachment | None = field(default=None, repr=False)

    def ensure_delivery_window(self) -> None:
        if self.expires_at is not None and self.expires_at <= datetime.now(UTC):
            raise EmailProviderError("Email delivery window expired", ProviderFailureKind.EXPIRED)


@dataclass(frozen=True)
class EmailDeliveryResult:
    """Provider acceptance details for a submitted email."""

    provider_name: str
    provider_message_id: str | None


class EmailProviderError(RuntimeError):
    """Normalized provider error that preserves delivery ambiguity."""

    def __init__(
        self,
        message: str,
        kind: ProviderFailureKind,
        *,
        code: EmailFailureCode | None = None,
        http_status: int | None = None,
        provider_code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.failure = DeliveryFailure(
            kind, code or DeliveryFailure.from_kind(kind).code, http_status, provider_code
        )


class EmailProvider(ABC):
    """Interface implemented by all external email providers."""

    provider_name: str

    @abstractmethod
    async def send_email(self, email_content: EmailContent) -> EmailDeliveryResult:
        """Submit one email and return the provider's acceptance identifier."""

    async def close(self) -> None:
        """Release resources held by the provider adapter."""
        return None
