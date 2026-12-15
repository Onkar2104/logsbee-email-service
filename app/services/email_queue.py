"""Transactional queue operations. Provider requests run outside these transactions."""

import hmac
import json
import logging
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from cryptography.exceptions import InvalidTag
from pydantic import TypeAdapter
from sqlalchemy import func, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.delivery_failures import DeliveryFailure, EmailFailureCode
from app.core.observability import STAGE_DURATION, log_event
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


SubmissionKey = tuple[UUID, str, str]
PreparedSubmission = tuple[
    EmailSubmission,
    bytes,
    bytes,
    datetime | None,
    datetime | None,
    datetime,
    bool,
]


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
        return (await self.submit_many(session, [request]))[0]

    async def submit_many(
        self, session: AsyncSession, requests: list[EmailSubmission]
    ) -> list[QueuedEmail]:
        """Persist a request batch with one insert and at most one replay lookup."""
        if not requests:
            return []
        now = datetime.now(UTC)
        prepared: dict[SubmissionKey, PreparedSubmission] = {}
        for request in requests:
            scheduled_at = normalize_timestamp(request.scheduled_at)
            expires_at = normalize_timestamp(request.expires_at)
            available_at = max(now, scheduled_at) if scheduled_at else now
            excluded_content_fields = {"attempt_id"}
            if request.content.attachment is None:
                # Keep fingerprints compatible with email requests queued before attachments.
                excluded_content_fields.add("attachment")
            content = EMAIL_CONTENT.dump_json(request.content, exclude=excluded_content_fields)
            request_metadata = json.dumps(
                [request.priority, str(scheduled_at), str(expires_at)], separators=(",", ":")
            ).encode()
            digest = self.encryption.digest(request_metadata + content)
            key = (request.service_client_id, request.product, request.idempotency_key)
            previous = prepared.get(key)
            if previous is not None and not hmac.compare_digest(previous[1], digest):
                raise IdempotencyConflict(
                    "Idempotency key has already been used for another request"
                )
            prepared.setdefault(
                key,
                (
                    request,
                    digest,
                    content,
                    scheduled_at,
                    expires_at,
                    available_at,
                    expires_at is None or expires_at > available_at,
                ),
            )

        keys = list(prepared)
        insert_values: list[dict[str, object]] = []
        email_ids: dict[SubmissionKey, QueuedEmail] = {}
        invalid_keys: set[SubmissionKey] = set()
        for key, values in prepared.items():
            request, digest, content, scheduled_at, expires_at, available_at, valid_window = values
            if not valid_window:
                invalid_keys.add(key)
                continue
            email_id = uuid4()
            insert_values.append(
                {
                    "id": email_id,
                    "service_client_id": request.service_client_id,
                    "product": request.product,
                    "idempotency_key": request.idempotency_key,
                    "request_digest": digest,
                    "status": EmailStatus.SCHEDULED if available_at > now else EmailStatus.QUEUED,
                    "priority": request.priority,
                    "payload": self.encryption.encrypt(email_id, content),
                    "available_at": available_at,
                    "scheduled_at": scheduled_at,
                    "expires_at": expires_at,
                }
            )
        if invalid_keys:
            existing_invalid = await session.scalars(
                select(QueuedEmail).where(
                    tuple_(
                        QueuedEmail.service_client_id,
                        QueuedEmail.product,
                        QueuedEmail.idempotency_key,
                    ).in_(list(invalid_keys))
                )
            )
            for email in existing_invalid:
                key = (email.service_client_id, email.product, email.idempotency_key)
                if not hmac.compare_digest(email.request_digest, prepared[key][1]):
                    raise IdempotencyConflict(
                        "Idempotency key has already been used for another request"
                    )
                email_ids[key] = email
            if any(key not in email_ids for key in invalid_keys):
                raise ValueError("Expiration must be later than the first eligible delivery time")
        if insert_values:
            inserted = (
                insert(QueuedEmail)
                .values(insert_values)
                .on_conflict_do_nothing(constraint="uq_queued_emails_idempotency")
                .returning(QueuedEmail)
                .cte("inserted_emails")
            )
            with STAGE_DURATION.labels("queue_insert_statement").time():
                created_emails = await session.scalars(
                    select(QueuedEmail).from_statement(
                        select(inserted, func.pg_notify(QUEUE_CHANNEL, ""))
                    )
                )
            for email in created_emails:
                email_ids[(email.service_client_id, email.product, email.idempotency_key)] = email

        unresolved = [key for key in keys if key not in email_ids]
        if unresolved:
            existing_emails = await session.scalars(
                select(QueuedEmail).where(
                    tuple_(
                        QueuedEmail.service_client_id,
                        QueuedEmail.product,
                        QueuedEmail.idempotency_key,
                    ).in_(unresolved)
                )
            )
            for email in existing_emails:
                key = (email.service_client_id, email.product, email.idempotency_key)
                expected_digest = prepared[key][1]
                if not hmac.compare_digest(email.request_digest, expected_digest):
                    raise IdempotencyConflict(
                        "Idempotency key has already been used for another request"
                    )
                email_ids[key] = email
        if any(key not in email_ids for key in keys):
            raise IdempotencyConflict("Idempotency key has already been used for another request")
        return [
            email_ids[(item.service_client_id, item.product, item.idempotency_key)]
            for item in requests
        ]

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
                log_email_expired(email.id)
                return None
            if email.payload is None:
                failure = DeliveryFailure(
                    ProviderFailureKind.PERMANENT, EmailFailureCode.QUEUE_PAYLOAD_MISSING
                )
                email.set_failure(failure)
                close_email(email, EmailStatus.FAILED, now)
                log_delivery_failure("email_queue_payload_missing", email.id, failure)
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
                failure = DeliveryFailure(
                    ProviderFailureKind.PERMANENT, EmailFailureCode.RECIPIENT_SUPPRESSED
                )
                email.set_failure(failure)
                close_email(email, EmailStatus.FAILED, now)
                log_delivery_failure("email_recipient_suppressed", email.id, failure)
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
                now = datetime.now(UTC)
                failure = DeliveryFailure(
                    ProviderFailureKind.RETRYABLE, EmailFailureCode.QUEUE_PAYLOAD_UNREADABLE
                )
                email.set_failure(failure)
                close_email(email, EmailStatus.RETRYING, now)
                email.available_at = now + self.retry_policy.delay(1)
                log_delivery_failure("email_queue_payload_unreadable", email.id, failure)
                log_retry_scheduled(email)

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
        result: EmailDeliveryResult | DeliveryFailure | ProviderFailureKind,
        *,
        attempt_id: UUID | None = None,
        allow_failover: bool = False,
        rejected_domain: str | None = None,
    ) -> bool:
        if isinstance(result, ProviderFailureKind):
            result = DeliveryFailure.from_kind(result)
        keep_claim = False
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
            attempt_fields: dict[str, str | int] = {
                "attempt_id": str(attempt.id),
                "attempt_number": attempt.attempt_number,
                "provider": attempt.provider,
            }
            if isinstance(result, EmailDeliveryResult):
                attempt.outcome = "accepted"
                if result.provider_message_id:
                    attempt.provider_message_id = result.provider_message_id.strip().strip("<>")[
                        :255
                    ]
                close_email(email, EmailStatus.ACCEPTED, now)
            else:
                attempt.outcome = result.kind.value
                attempt.set_failure(result)
                email.set_failure(result)
                if result.kind is ProviderFailureKind.AMBIGUOUS:
                    close_email(email, EmailStatus.DELIVERY_UNKNOWN, now)
                elif result.kind is ProviderFailureKind.EXPIRED:
                    close_email(email, EmailStatus.EXPIRED, now)
                elif result.kind is ProviderFailureKind.RETRYABLE:
                    keep_claim = (
                        allow_failover and email.attempt_count <= self.retry_policy.max_retries
                    )
                    if not keep_claim:
                        self.schedule_retry(email, now)
                else:
                    close_email(email, EmailStatus.FAILED, now)
        if isinstance(result, EmailDeliveryResult):
            log_event("email_provider_accepted", email_id=str(claim.email_id), **attempt_fields)
        else:
            event = "email_attempt_failed"
            if result.code is EmailFailureCode.RECIPIENT_DOMAIN_BLOCKED:
                event = "email_recipient_domain_rejected"
                if rejected_domain is not None:
                    attempt_fields["recipient_domain"] = rejected_domain
            elif result.kind is ProviderFailureKind.AMBIGUOUS:
                event = "email_delivery_outcome_unknown"
            elif result.kind is ProviderFailureKind.EXPIRED:
                log_email_expired(claim.email_id)
            log_delivery_failure(event, claim.email_id, result, **attempt_fields)
        return keep_claim

    def schedule_retry(self, email: QueuedEmail, now: datetime) -> None:
        if email.attempt_count > self.retry_policy.max_retries:
            close_email(email, EmailStatus.FAILED, now)
            log_event(
                "email_retry_exhausted",
                logging.WARNING,
                email_id=str(email.id),
                attempt_count=email.attempt_count,
            )
            return
        next_attempt_at = now + self.retry_policy.delay(max(1, email.attempt_count))
        if email.expires_at is not None and next_attempt_at >= email.expires_at:
            close_email(email, EmailStatus.EXPIRED, now)
            log_email_expired(email.id)
        else:
            close_email(email, EmailStatus.RETRYING, now)
            email.available_at = next_attempt_at
            log_retry_scheduled(email)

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
                log_email_expired(email.id)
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
                    failure = DeliveryFailure(
                        ProviderFailureKind.AMBIGUOUS, EmailFailureCode.ATTEMPT_LEASE_EXPIRED
                    )
                    attempt.outcome = ProviderFailureKind.AMBIGUOUS
                    attempt.finished_at = now
                    attempt.set_failure(failure)
                    email.set_failure(failure)
                    close_email(email, EmailStatus.DELIVERY_UNKNOWN, now)
                    log_delivery_failure(
                        "email_delivery_outcome_unknown",
                        email.id,
                        failure,
                        attempt_id=str(attempt.id),
                        provider=attempt.provider,
                    )
                elif attempt is not None:
                    self.schedule_retry(email, now)
                elif email.expires_at is not None and email.expires_at <= now:
                    close_email(email, EmailStatus.EXPIRED, now)
                    log_email_expired(email.id)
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
    if status is EmailStatus.EXPIRED:
        email.set_failure(DeliveryFailure.from_kind(ProviderFailureKind.EXPIRED))
    elif status in (EmailStatus.ACCEPTED, EmailStatus.DELIVERED, EmailStatus.CANCELLED):
        email.set_failure(None)


def log_delivery_failure(
    event: str, email_id: UUID, failure: DeliveryFailure, **fields: str | int
) -> None:
    if failure.http_status is not None:
        fields["provider_http_status"] = failure.http_status
    if failure.provider_code is not None:
        fields["provider_code"] = failure.provider_code
    log_event(
        event,
        logging.WARNING,
        email_id=str(email_id),
        failure_code=failure.code.value,
        failure_kind=failure.kind.value,
        detail=failure.code.detail,
        **fields,
    )


def log_retry_scheduled(email: QueuedEmail) -> None:
    log_event(
        "email_retry_scheduled",
        email_id=str(email.id),
        attempt_count=email.attempt_count,
        next_attempt_at=email.available_at.isoformat(),
    )


def log_email_expired(email_id: UUID) -> None:
    code = EmailFailureCode.EMAIL_EXPIRED
    log_event("email_expired", email_id=str(email_id), failure_code=code.value, detail=code.detail)
