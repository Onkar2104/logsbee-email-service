"""Shared circuit state for delivery providers."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Integer, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class ProviderCircuit(Base):
    __tablename__ = "provider_circuits"

    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer)
    generation: Mapped[int] = mapped_column(Integer)
    opened_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    probe_id: Mapped[UUID | None]
    probe_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ProviderEvent(Base):
    __tablename__ = "provider_events"

    fingerprint: Mapped[bytes] = mapped_column(LargeBinary, primary_key=True)
    attempt_id: Mapped[UUID] = mapped_column(
        ForeignKey("email_attempts.id", ondelete="CASCADE"), index=True
    )
    event_type: Mapped[str] = mapped_column(String(32))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class SuppressedRecipient(Base):
    __tablename__ = "suppressed_recipients"

    product: Mapped[str] = mapped_column(String(100), primary_key=True)
    recipient_digest: Mapped[bytes] = mapped_column(LargeBinary, primary_key=True)
    reason: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
