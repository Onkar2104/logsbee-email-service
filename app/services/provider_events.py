"""Verify provider callbacks and reconcile queue state without storing their raw payloads."""

import base64
import binascii
import hashlib
import hmac
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.delivery_failures import DeliveryFailure, EmailFailureCode
from app.core.payload_encryption import PayloadEncryption
from app.core.settings import Settings
from app.models import EmailAttempt, ProviderEvent, QueuedEmail, SuppressedRecipient
from app.models.email_queue import EmailStatus
from app.providers.base import ProviderFailureKind
from app.services.email_queue import close_email


class WebhookProvider(StrEnum):
    MAILJET = "mailjet"
    BREVO = "brevo"
    RESEND = "resend"


class WebhookAuthenticationError(ValueError):
    """The callback is unconfigured, unauthenticated, or outside its signature window."""


@dataclass(frozen=True)
class DeliveryEvent:
    status: EmailStatus
    event_type: str
    occurred_at: datetime
    attempt_id: UUID | None
    message_id: str | None
    recipient: str | None
    suppress_recipient: bool = False


def validate_webhook_signature(
    provider: WebhookProvider,
    headers: Mapping[str, str],
    body: bytes,
    settings: Settings,
) -> None:
    authorization = headers.get("authorization", "").encode()
    if provider is WebhookProvider.MAILJET:
        if settings.mailjet_webhook_username and settings.mailjet_webhook_password:
            credentials = f"{settings.mailjet_webhook_username}:{settings.mailjet_webhook_password}"
            if hmac.compare_digest(
                authorization, b"Basic " + base64.b64encode(credentials.encode())
            ):
                return
    elif provider is WebhookProvider.BREVO:
        if settings.brevo_webhook_token and hmac.compare_digest(
            authorization, f"Bearer {settings.brevo_webhook_token}".encode()
        ):
            return
    elif validate_resend_signature(headers, body, settings.resend_webhook_secret):
        return
    raise WebhookAuthenticationError("Webhook authentication failed")


def validate_resend_signature(headers: Mapping[str, str], body: bytes, secret: str) -> bool:
    event_id = headers.get("svix-id", "")
    timestamp = headers.get("svix-timestamp", "")
    signature = headers.get("svix-signature", "")
    if not secret.startswith("whsec_") or not event_id or not timestamp:
        return False
    try:
        signed_at = int(timestamp)
        key = base64.b64decode(secret.removeprefix("whsec_"), validate=True)
    except (ValueError, binascii.Error):
        return False
    if not key or abs(datetime.now(UTC).timestamp() - signed_at) > 300:
        return False
    signed = f"{event_id}.{timestamp}.".encode() + body
    expected = b"v1," + base64.b64encode(hmac.digest(key, signed, "sha256"))
    return any(hmac.compare_digest(item, expected) for item in signature.encode().split())


EVENT_STATES = {
    "sent": EmailStatus.ACCEPTED,
    "request": EmailStatus.ACCEPTED,
    "delivered": EmailStatus.DELIVERED,
    "bounce": EmailStatus.BOUNCED,
    "bounced": EmailStatus.BOUNCED,
    "hard_bounce": EmailStatus.BOUNCED,
    "soft_bounce": EmailStatus.BOUNCED,
    "blocked": EmailStatus.FAILED,
    "failed": EmailStatus.FAILED,
    "invalid_email": EmailStatus.BOUNCED,
    "suppressed": EmailStatus.FAILED,
    "spam": EmailStatus.BOUNCED,
    "complained": EmailStatus.BOUNCED,
    "unsub": EmailStatus.BOUNCED,
    "unsubscribed": EmailStatus.BOUNCED,
}


def normalize_message_id(value: object) -> str | None:
    if type(value) is int or isinstance(value, str):
        normalized = str(value).strip().strip("<>")
        if 0 < len(normalized) <= 255:
            return normalized
    return None


def parse_event_time(value: object) -> datetime | None:
    try:
        if isinstance(value, str) and not value.isdigit():
            timestamp = datetime.fromisoformat(value)
            return timestamp.astimezone(UTC) if timestamp.utcoffset() is not None else None
        if type(value) is int or isinstance(value, str):
            return datetime.fromtimestamp(int(value), UTC)
    except (ValueError, OverflowError, OSError):
        return None
    return None


def parse_callback(provider: WebhookProvider, raw: object) -> DeliveryEvent | None:
    if not isinstance(raw, dict):
        return None
    name: object
    if provider is WebhookProvider.RESEND:
        data = raw.get("data")
        raw_event = raw.get("type")
        if (
            not isinstance(data, dict)
            or not isinstance(raw_event, str)
            or not raw_event.startswith("email.")
        ):
            return None
        name = raw_event.removeprefix("email.")
        message_id = data.get("email_id")
        tags = data.get("tags")
        attempt_tag = tags.get("logsbee_attempt") if isinstance(tags, dict) else None
        recipients = data.get("to")
        recipient = recipients[0] if isinstance(recipients, list) and len(recipients) == 1 else None
        occurred = raw.get("created_at")
        bounce = data.get("bounce")
        permanent_bounce = (
            isinstance(bounce, dict) and str(bounce.get("type", "")).lower() == "permanent"
        )
    else:
        name = raw.get("event")
        recipient = raw.get("email")
        if provider is WebhookProvider.MAILJET:
            attempt_tag = raw.get("CustomID")
            message_id = raw.get("MessageID")
            occurred = raw.get("time")
            permanent_bounce = raw.get("hard_bounce") is True
        else:
            message_id = raw.get("message-id")
            tags = raw.get("tags")
            attempt_tag = (
                next(
                    (
                        tag.removeprefix("logsbee-")
                        for tag in tags
                        if isinstance(tag, str) and tag.startswith("logsbee-")
                    ),
                    None,
                )
                if isinstance(tags, list)
                else None
            )
            occurred = raw.get("ts_event") or raw.get("ts")
            permanent_bounce = name == "hard_bounce"
    status = EVENT_STATES.get(name) if isinstance(name, str) else None
    if status is None or not isinstance(name, str):
        return None
    occurred_at = parse_event_time(occurred)
    if occurred_at is None:
        return None
    now = datetime.now(UTC)
    if not now - timedelta(days=7) <= occurred_at <= now + timedelta(minutes=5):
        return None
    try:
        attempt_id = UUID(attempt_tag) if isinstance(attempt_tag, str) else None
    except ValueError:
        return None
    return DeliveryEvent(
        status,
        name,
        occurred_at,
        attempt_id,
        normalize_message_id(message_id),
        recipient if isinstance(recipient, str) and 0 < len(recipient) <= 320 else None,
        permanent_bounce
        or name in {"spam", "complained", "unsub", "unsubscribed", "invalid_email"},
    )


async def reconcile_provider_event(
    session: AsyncSession,
    provider: WebhookProvider,
    event: DeliveryEvent,
    encryption: PayloadEncryption | None,
) -> bool:
    if event.attempt_id is None and event.message_id is None:
        return False
    match = (
        EmailAttempt.id == event.attempt_id
        if event.attempt_id is not None
        else EmailAttempt.provider_message_id == event.message_id
    )
    attempts = list(
        await session.scalars(
            select(EmailAttempt).where(EmailAttempt.provider == provider, match).limit(2)
        )
    )
    if len(attempts) != 1:
        return False
    attempt = attempts[0]
    email = await session.scalar(
        select(QueuedEmail).where(QueuedEmail.id == attempt.email_id).with_for_update()
    )
    if email is None:
        return False
    await session.refresh(attempt)
    if (
        attempt.provider_message_id
        and event.message_id
        and attempt.provider_message_id != event.message_id
    ):
        return False
    if attempt.outcome not in (
        None,
        ProviderFailureKind.AMBIGUOUS,
        "accepted",
        "delivered",
        "bounced",
        "failed",
    ):
        return False
    fingerprint = hashlib.sha256(
        json.dumps(
            [
                str(attempt.id),
                event.event_type,
                event.occurred_at.isoformat(),
                event.message_id,
            ]
        ).encode()
    ).digest()
    now = datetime.now(UTC)
    inserted = await session.scalar(
        insert(ProviderEvent)
        .values(
            fingerprint=fingerprint,
            attempt_id=attempt.id,
            event_type=event.event_type,
            received_at=now,
        )
        .on_conflict_do_nothing()
        .returning(ProviderEvent.fingerprint)
    )
    if inserted is None:
        return False
    if event.suppress_recipient and event.recipient and encryption is not None:
        await session.execute(
            insert(SuppressedRecipient)
            .values(
                product=email.product,
                recipient_digest=encryption.recipient_digest(event.recipient),
                reason=event.event_type,
                created_at=now,
            )
            .on_conflict_do_nothing()
        )
    if attempt.attempt_number == email.attempt_count and email.status in {
        EmailStatus.PROCESSING,
        EmailStatus.DELIVERY_UNKNOWN,
        EmailStatus.ACCEPTED,
    }:
        attempt.provider_message_id = event.message_id or attempt.provider_message_id
        attempt.outcome = event.status.value
        attempt.finished_at = attempt.finished_at or now
        close_email(email, event.status, now)
        if event.status in (EmailStatus.FAILED, EmailStatus.BOUNCED):
            failure = DeliveryFailure(
                ProviderFailureKind.PERMANENT, EmailFailureCode.PROVIDER_REPORTED_FAILURE
            )
            if attempt.failure_code is None:
                attempt.set_failure(failure)
            email.set_failure(failure)
    return True
