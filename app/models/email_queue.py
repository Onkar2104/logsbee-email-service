"""Persisted email queue, delivery attempts, and worker heartbeats."""

from datetime import datetime
from enum import IntEnum, StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.delivery_failures import DeliveryFailure
from app.database.base import Base


class EmailPriority(IntEnum):
    NORMAL = 0
    HIGH = 1
    CRITICAL = 2


class EmailStatus(StrEnum):
    QUEUED = "queued"
    SCHEDULED = "scheduled"
    PROCESSING = "processing"
    RETRYING = "retrying"
    ACCEPTED = "accepted"
    DELIVERED = "delivered"
    FAILED = "failed"
    BOUNCED = "bounced"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    DELIVERY_UNKNOWN = "delivery_unknown"


PENDING_EMAIL_STATUSES = (EmailStatus.QUEUED, EmailStatus.SCHEDULED, EmailStatus.RETRYING)


class EmailFailureColumns:
    """Bounded diagnostics without messages, credentials, or raw transport data."""

    failure_code: Mapped[str | None] = mapped_column(String(40))
    failure_http_status: Mapped[int | None] = mapped_column(SmallInteger)
    failure_provider_code: Mapped[str | None] = mapped_column(String(40))

    def set_failure(self, failure: DeliveryFailure | None) -> None:
        self.failure_code = failure.code.value if failure else None
        self.failure_http_status = failure.http_status if failure else None
        self.failure_provider_code = failure.provider_code if failure else None


class QueuedEmail(EmailFailureColumns, Base):
    """Delivery state and encrypted content for one email submission."""

    __tablename__ = "queued_emails"
    __table_args__ = (
        UniqueConstraint(
            "service_client_id", "product", "idempotency_key", name="uq_queued_emails_idempotency"
        ),
        CheckConstraint(
            "status IN ('queued','scheduled','processing','retrying','accepted','delivered',"
            "'failed','bounced','cancelled','expired','delivery_unknown')",
            name="ck_queued_emails_status",
        ),
        CheckConstraint("priority BETWEEN 0 AND 2", name="ck_queued_emails_priority"),
        CheckConstraint("attempt_count >= 0", name="ck_queued_emails_attempt_count"),
        CheckConstraint(
            "(status = 'processing' AND lease_id IS NOT NULL AND lease_expires_at IS NOT NULL)"
            " OR (status <> 'processing' AND lease_id IS NULL AND lease_expires_at IS NULL)",
            name="ck_queued_emails_processing_lease",
        ),
        Index(
            "ix_queued_emails_claim",
            text("priority DESC"),
            "available_at",
            "id",
            postgresql_where=text("status IN ('queued','scheduled','retrying')"),
        ),
        Index(
            "ix_queued_emails_lease",
            "lease_expires_at",
            postgresql_where=text("status = 'processing'"),
        ),
        Index("ix_queued_emails_product_history", "product", "created_at", "id"),
        Index("ix_queued_emails_updated_at", "updated_at", "id"),
        Index(
            "ix_queued_emails_pending_expiration",
            "expires_at",
            postgresql_where=text("status IN ('queued','scheduled','retrying')"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    service_client_id: Mapped[UUID] = mapped_column(ForeignKey("service_clients.id"))
    product: Mapped[str] = mapped_column(String(100))
    idempotency_key: Mapped[str] = mapped_column(String(128))
    request_digest: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(String(24))
    priority: Mapped[int] = mapped_column(SmallInteger)
    attempt_count: Mapped[int] = mapped_column(SmallInteger, default=0)
    payload: Mapped[bytes | None] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_id: Mapped[UUID | None]
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EmailAttempt(EmailFailureColumns, Base):
    """One external delivery attempt and its observed result."""

    __tablename__ = "email_attempts"
    __table_args__ = (
        UniqueConstraint("email_id", "attempt_number", name="uq_email_attempts_number"),
        CheckConstraint("attempt_number > 0", name="ck_email_attempts_number"),
        Index("ix_email_attempts_provider_message", "provider", "provider_message_id"),
        Index("ix_email_attempts_lease", "lease_id", "attempt_number"),
        Index("ix_email_attempts_started", "started_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    lease_id: Mapped[UUID]
    email_id: Mapped[UUID] = mapped_column(ForeignKey("queued_emails.id", ondelete="CASCADE"))
    attempt_number: Mapped[int] = mapped_column(SmallInteger)
    provider: Mapped[str] = mapped_column(String(32))
    provider_message_id: Mapped[str | None] = mapped_column(String(255))
    outcome: Mapped[str | None] = mapped_column(String(24))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WorkerHeartbeat(Base):
    """Latest health signal from a running delivery worker."""

    __tablename__ = "worker_heartbeats"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    concurrency: Mapped[int] = mapped_column(SmallInteger)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
