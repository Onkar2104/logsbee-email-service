"""Transactional queue operations. Provider requests run outside these transactions."""

import hmac
import json
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from cryptography.exceptions import InvalidTag
from pydantic import TypeAdapter
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.observability import STAGE_DURATION
from app.core.payload_encryption import PayloadEncryption
from app.models.email_queue import (
    PENDING_EMAIL_STATUSES,
    EmailAttempt,
    EmailPriority,
    EmailStatus,
    QueuedEmail,
    WorkerHeartbeat,
)
from app.models.provider_delivery import SuppressedRecipient
from app.providers.base import EmailContent, EmailDeliveryResult, ProviderFailureKind

QUEUE_CHANNEL = "logsbee_email_queue"
EMAIL_CONTENT = TypeAdapter(EmailContent)


class IdempotencyConflict(ValueError):
    """The caller reused a key with a different request."""


@dataclass(frozen=True)
class EmailSubmission:
    service_client_id: UUID
    product: str
    idempotency_key: str
    content: EmailContent
    priority: EmailPriority = EmailPriority.NORMAL
    scheduled_at: datetime | None = None
    expires_at: datetime | None = None


@dataclass(frozen=True)
class EmailClaim:
    email_id: UUID
    lease_id: UUID


@dataclass(frozen=True)
class EmailWork:
    content: EmailContent
    expires_at: datetime | None
    attempt_id: UUID
    queued_at: datetime
    available_at: datetime


@dataclass(frozen=True)
class RetryPolicy:
    max_retries: int
    initial_seconds: float
    max_seconds: float

    def delay(self, attempt_number: int) -> timedelta:
        ceiling = min(self.max_seconds, self.initial_seconds * 2 ** (attempt_number - 1))
        return timedelta(seconds=random.uniform(ceiling / 2, ceiling))


class EmailQueue:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        encryption: PayloadEncryption,
        retry_policy: RetryPolicy,
        lease_seconds: float,
    ) -> None:
        self.sessions = sessions
        self.encryption = encryption
        self.retry_policy = retry_policy
        self.lease_duration = timedelta(seconds=lease_seconds)

    async def submit(self, session: AsyncSession, request: EmailSubmission) -> QueuedEmail:
        """Insert into the caller's transaction. Notify listeners only after it commits."""
        now = datetime.now(UTC)
        scheduled_at = normalize_timestamp(request.scheduled_at)
        expires_at = normalize_timestamp(request.expires_at)
        available_at = max(now, scheduled_at) if scheduled_at else now
        content = EMAIL_CONTENT.dump_json(request.content, exclude={"attempt_id"})
        request_metadata = json.dumps(
            [request.priority, str(scheduled_at), str(expires_at)], separators=(",", ":")
        ).encode()
        digest = self.encryption.digest(request_metadata + content)
        identity = (
            QueuedEmail.service_client_id == request.service_client_id,
            QueuedEmail.product == request.product,
            QueuedEmail.idempotency_key == request.idempotency_key,
        )
        has_delivery_window = expires_at is None or expires_at > available_at
        if has_delivery_window:
            email_id = uuid4()
            inserted = (
                insert(QueuedEmail)
                .values(
                    id=email_id,
                    service_client_id=request.service_client_id,
                    product=request.product,
                    idempotency_key=request.idempotency_key,
                    request_digest=digest,
                    status=EmailStatus.SCHEDULED if available_at > now else EmailStatus.QUEUED,
                    priority=request.priority,
                    payload=self.encryption.encrypt(email_id, content),
                    available_at=available_at,
                    scheduled_at=scheduled_at,
                    expires_at=expires_at,
                )
                .on_conflict_do_nothing(constraint="uq_queued_emails_idempotency")
                .returning(QueuedEmail)
                .cte("inserted_email")
            )
            with STAGE_DURATION.labels("queue_insert_statement").time():
                created: QueuedEmail | None = await session.scalar(
                    select(QueuedEmail).from_statement(
                        select(inserted, func.pg_notify(QUEUE_CHANNEL, ""))
                    )
                )
            if created is not None:
                return created
        existing = await session.scalar(select(QueuedEmail).where(*identity))
        if existing is None and not has_delivery_window:
            raise ValueError("Expiration must be later than the first eligible delivery time")
        if existing is None or not hmac.compare_digest(existing.request_digest, digest):
            raise IdempotencyConflict("Idempotency key has already been used for another request")
        return existing

    async def claim(self, *, critical_only: bool = False) -> EmailClaim | None:
        now = datetime.now(UTC)
        query = (
            select(QueuedEmail)
            .where(
                QueuedEmail.status.in_(PENDING_EMAIL_STATUSES),
                QueuedEmail.available_at <= now,
                QueuedEmail.expires_at.is_(None) | (QueuedEmail.expires_at > now),
            )
            .order_by(QueuedEmail.priority.desc(), QueuedEmail.available_at, QueuedEmail.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if critical_only:
            query = query.where(QueuedEmail.priority == EmailPriority.CRITICAL)
        async with self.sessions.begin() as session:
            email = await session.scalar(query)
            if email is None:
                return None
            lease_id = uuid4()
            email.status = EmailStatus.PROCESSING
            email.lease_id = lease_id
            email.lease_expires_at = now + self.lease_duration
            email.updated_at = now
            return EmailClaim(email.id, lease_id)

    @staticmethod
    async def _lock_claim(session: AsyncSession, claim: EmailClaim) -> QueuedEmail | None:
        return await session.scalar(
            select(QueuedEmail)
            .where(QueuedEmail.id == claim.email_id, QueuedEmail.lease_id == claim.lease_id)
            .with_for_update()
        )

    async def begin_attempt(self, claim: EmailClaim, provider_name: str) -> EmailWork | None:
        async with self.sessions.begin() as session:
            email = await self._lock_claim(session, claim)
            now = datetime.now(UTC)
            if email is None or email.lease_expires_at is None or email.lease_expires_at <= now:
                return None
            if email.expires_at is not None and email.expires_at <= now:
                close_email(email, EmailStatus.EXPIRED, now)
                return None
            if email.payload is None:
                close_email(email, EmailStatus.FAILED, now)
                return None
            previous = await self.latest_attempt(session, claim.lease_id)
            if previous is not None and (
                previous.finished_at is None or previous.outcome != ProviderFailureKind.RETRYABLE
            ):
                return None
            try:
                content = EMAIL_CONTENT.validate_json(
                    self.encryption.decrypt(email.id, email.payload)
                )
            except (InvalidTag, ValueError):
                raise ValueError("Queued payload could not be decrypted or decoded") from None
            suppressed = await session.scalar(
                select(SuppressedRecipient.recipient_digest)
                .where(
                    SuppressedRecipient.product == email.product,
                    SuppressedRecipient.recipient_digest.in_(
                        [
                            self.encryption.recipient_digest(address)
                            for address in content.recipients
                        ]
                    ),
                )
                .limit(1)
            )
            if suppressed is not None:
                close_email(email, EmailStatus.FAILED, now)
                return None
            email.attempt_count += 1
            email.lease_expires_at = now + self.lease_duration
            email.updated_at = now
            attempt_id = uuid4()
            session.add(
                EmailAttempt(
                    id=attempt_id,
                    lease_id=claim.lease_id,
                    email_id=email.id,
                    attempt_number=email.attempt_count,
                    provider=provider_name,
                    started_at=now,
                )
            )
            return EmailWork(
                content, email.expires_at, attempt_id, email.created_at, email.available_at
            )

    @staticmethod
    async def latest_attempt(session: AsyncSession, lease_id: UUID | None) -> EmailAttempt | None:
        return await session.scalar(
            select(EmailAttempt)
            .where(EmailAttempt.lease_id == lease_id)
            .order_by(EmailAttempt.attempt_number.desc())
            .limit(1)
        )

    async def fail_unreadable_claim(self, claim: EmailClaim) -> None:
        async with self.sessions.begin() as session:
            email = await self._lock_claim(session, claim)
            if email is not None:
                # Preserve the envelope for recovery if the worker has the wrong key.
                close_email(email, EmailStatus.RETRYING, datetime.now(UTC))
                email.available_at = datetime.now(UTC) + self.retry_policy.delay(1)

    async def renew(self, claim: EmailClaim) -> None:
        async with self.sessions.begin() as session:
            now = datetime.now(UTC)
            await session.execute(
                update(QueuedEmail)
                .where(
                    QueuedEmail.id == claim.email_id,
                    QueuedEmail.lease_id == claim.lease_id,
                    QueuedEmail.lease_expires_at > now,
                )
                .values(lease_expires_at=now + self.lease_duration)
            )

    async def finish(
        self,
        claim: EmailClaim,
        result: EmailDeliveryResult | ProviderFailureKind,
        *,
        attempt_id: UUID | None = None,
        allow_failover: bool = False,
    ) -> bool:
        async with self.sessions.begin() as session:
            email = await self._lock_claim(session, claim)
            attempt = await self.latest_attempt(session, claim.lease_id)
            if (
                email is None
                or attempt is None
                or attempt.finished_at is not None
                or (attempt_id is not None and attempt_id != attempt.id)
            ):
                return False
            now = datetime.now(UTC)
            attempt.finished_at = now
            if isinstance(result, EmailDeliveryResult):
                attempt.outcome = "accepted"
                if result.provider_message_id:
                    attempt.provider_message_id = result.provider_message_id.strip().strip("<>")[
                        :255
                    ]
                close_email(email, EmailStatus.ACCEPTED, now)
                return False
            attempt.outcome = result.value
            if result is ProviderFailureKind.AMBIGUOUS:
                close_email(email, EmailStatus.DELIVERY_UNKNOWN, now)
            elif result is ProviderFailureKind.EXPIRED:
                close_email(email, EmailStatus.EXPIRED, now)
            elif result is ProviderFailureKind.RETRYABLE:
                if allow_failover and email.attempt_count <= self.retry_policy.max_retries:
                    return True
                self.schedule_retry(email, now)
            else:
                close_email(email, EmailStatus.FAILED, now)
            return False

    def schedule_retry(self, email: QueuedEmail, now: datetime) -> None:
        if email.attempt_count > self.retry_policy.max_retries:
            close_email(email, EmailStatus.FAILED, now)
            return
        next_attempt_at = now + self.retry_policy.delay(max(1, email.attempt_count))
        if email.expires_at is not None and next_attempt_at >= email.expires_at:
            close_email(email, EmailStatus.EXPIRED, now)
        else:
            close_email(email, EmailStatus.RETRYING, now)
            email.available_at = next_attempt_at

    async def defer_claim(self, claim: EmailClaim) -> None:
        async with self.sessions.begin() as session:
            email = await self._lock_claim(session, claim)
            if email is not None:
                attempt = await self.latest_attempt(session, claim.lease_id)
                if attempt is None or attempt.outcome == ProviderFailureKind.RETRYABLE:
                    self.schedule_retry(email, datetime.now(UTC))

    async def recover(self) -> None:
        """Recover abandoned claims without resending a possibly accepted email."""
        now = datetime.now(UTC)
        async with self.sessions.begin() as session:
            expired = await session.scalars(
                select(QueuedEmail)
                .where(
                    QueuedEmail.status.in_(PENDING_EMAIL_STATUSES), QueuedEmail.expires_at <= now
                )
                .order_by(QueuedEmail.expires_at)
                .limit(100)
                .with_for_update(skip_locked=True)
            )
            for email in expired:
                close_email(email, EmailStatus.EXPIRED, now)
            abandoned = await session.scalars(
                select(QueuedEmail)
                .where(
                    QueuedEmail.status == EmailStatus.PROCESSING,
                    QueuedEmail.lease_expires_at <= now,
                )
                .order_by(QueuedEmail.lease_expires_at)
                .limit(100)
                .with_for_update(skip_locked=True)
            )
            for email in abandoned:
                attempt = await self.latest_attempt(session, email.lease_id)
                if attempt is not None and attempt.finished_at is None:
                    attempt.outcome = ProviderFailureKind.AMBIGUOUS
                    attempt.finished_at = now
                    close_email(email, EmailStatus.DELIVERY_UNKNOWN, now)
                elif attempt is not None:
                    self.schedule_retry(email, now)
                elif email.expires_at is not None and email.expires_at <= now:
                    close_email(email, EmailStatus.EXPIRED, now)
                else:
                    close_email(email, EmailStatus.QUEUED, now)

    async def cancel(
        self, session: AsyncSession, email_id: UUID, product: str, client_id: UUID | None = None
    ) -> bool:
        ownership = [QueuedEmail.id == email_id, QueuedEmail.product == product]
        if client_id is not None:
            ownership.append(QueuedEmail.service_client_id == client_id)
        email = await session.scalar(select(QueuedEmail).where(*ownership).with_for_update())
        if email is None or email.status not in PENDING_EMAIL_STATUSES:
            return False
        now = datetime.now(UTC)
        expired = email.expires_at is not None and email.expires_at <= now
        close_email(email, EmailStatus.EXPIRED if expired else EmailStatus.CANCELLED, now)
        return not expired

    async def retry(self, session: AsyncSession, email: QueuedEmail) -> bool:
        """Bring forward a retry that still has an encrypted payload."""
        now = datetime.now(UTC)
        if (
            email.status != EmailStatus.RETRYING
            or email.payload is None
            or (email.expires_at is not None and email.expires_at <= now)
        ):
            return False
        email.available_at = now
        email.updated_at = now
        await session.execute(select(func.pg_notify(QUEUE_CHANNEL, "")))
        return True

    async def heartbeat(self, worker_id: UUID, concurrency: int) -> None:
        async with self.sessions.begin() as session:
            now = datetime.now(UTC)
            await session.execute(
                insert(WorkerHeartbeat)
                .values(id=worker_id, concurrency=concurrency, last_seen_at=now)
                .on_conflict_do_update(
                    index_elements=[WorkerHeartbeat.id], set_={"last_seen_at": now}
                )
            )


def normalize_timestamp(timestamp: datetime | None) -> datetime | None:
    if timestamp is None:
        return None
    if timestamp.utcoffset() is None:
        raise ValueError("Schedule and expiration require an explicit time zone")
    return timestamp.astimezone(UTC)


def close_email(email: QueuedEmail, status: EmailStatus, now: datetime) -> None:
    email.status = status
    email.lease_id = None
    email.lease_expires_at = None
    email.updated_at = now
    if status not in PENDING_EMAIL_STATUSES:
        email.payload = None
