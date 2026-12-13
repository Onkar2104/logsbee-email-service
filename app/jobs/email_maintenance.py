"""Process a bounded batch of retention or encryption rotation work."""

import argparse
import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import delete, func, select, text, tuple_
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.event_loop import create_event_loop
from app.core.payload_encryption import PayloadEncryption
from app.core.settings import Settings, get_settings
from app.database.local_database import load_local_database_url
from app.models import ProviderEvent, QueuedEmail, ServiceRequestLimit, WorkerHeartbeat
from app.models.email_queue import PENDING_EMAIL_STATUSES, EmailStatus
from app.services.email_queue import close_email

logger = logging.getLogger(__name__)
MAINTENANCE_LOCK = 667324092147018302
RETAINED_EMAIL_STATUSES = (
    EmailStatus.ACCEPTED,
    EmailStatus.DELIVERED,
    EmailStatus.FAILED,
    EmailStatus.BOUNCED,
    EmailStatus.CANCELLED,
    EmailStatus.EXPIRED,
)


@dataclass(frozen=True)
class MaintenanceResult:
    lock_acquired: bool
    expired_payloads: int = 0
    deleted_emails: int = 0
    deleted_events: int = 0
    deleted_counters: int = 0
    deleted_heartbeats: int = 0
    rotated_payloads: int = 0


class EmailMaintenance:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], settings: Settings) -> None:
        self.sessions = sessions
        self.settings = settings

    async def run_batch(
        self,
        *,
        dry_run: bool,
        task: Literal["cleanup", "rotate"] = "cleanup",
    ) -> MaintenanceResult:
        async with self.sessions.begin() as session:
            locked = await session.scalar(select(func.pg_try_advisory_xact_lock(MAINTENANCE_LOCK)))
            if not locked:
                return MaintenanceResult(lock_acquired=False)
            if task == "rotate":
                changed = await self.rotate_payloads(session, dry_run=dry_run)
                return MaintenanceResult(lock_acquired=True, rotated_payloads=changed)
            return await self.cleanup(session, dry_run=dry_run)

    async def rotate_payloads(self, session: AsyncSession, *, dry_run: bool) -> int:
        encryption = PayloadEncryption.from_settings(self.settings)
        rows = list(
            await session.scalars(
                select(QueuedEmail)
                .where(
                    QueuedEmail.status.in_(PENDING_EMAIL_STATUSES),
                    QueuedEmail.payload.is_not(None),
                    func.get_byte(QueuedEmail.payload, 0) != encryption.active_key_id,
                )
                .order_by(QueuedEmail.id)
                .limit(self.settings.email_maintenance_batch_size)
                .with_for_update(skip_locked=True)
            )
        )
        if not dry_run:
            for email in rows:
                if email.payload is not None:
                    decoded = encryption.decrypt(email.id, email.payload)
                    email.payload = encryption.encrypt(email.id, decoded)
        return len(rows)

    async def cleanup(self, session: AsyncSession, *, dry_run: bool) -> MaintenanceResult:
        limit = self.settings.email_maintenance_batch_size
        now = datetime.now(UTC)
        cutoff = now - timedelta(days=self.settings.email_log_retention_days)
        expired = list(
            await session.scalars(
                select(QueuedEmail)
                .where(
                    QueuedEmail.status.in_(PENDING_EMAIL_STATUSES), QueuedEmail.expires_at <= now
                )
                .order_by(QueuedEmail.expires_at, QueuedEmail.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        )
        emails = list(
            await session.scalars(
                select(QueuedEmail.id)
                .where(
                    QueuedEmail.updated_at < cutoff, QueuedEmail.status.in_(RETAINED_EMAIL_STATUSES)
                )
                .order_by(QueuedEmail.updated_at, QueuedEmail.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        )
        events = list(
            await session.scalars(
                select(ProviderEvent.fingerprint)
                .where(ProviderEvent.received_at < cutoff)
                .order_by(ProviderEvent.received_at, ProviderEvent.fingerprint)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        )
        counters = list(
            await session.execute(
                select(ServiceRequestLimit.service_client_id, ServiceRequestLimit.minute)
                .where(ServiceRequestLimit.minute < now - timedelta(days=1))
                .order_by(ServiceRequestLimit.minute, ServiceRequestLimit.service_client_id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        )
        heartbeats = list(
            await session.scalars(
                select(WorkerHeartbeat.id)
                .where(WorkerHeartbeat.last_seen_at < cutoff)
                .order_by(WorkerHeartbeat.last_seen_at, WorkerHeartbeat.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        )
        if not dry_run:
            for email in expired:
                close_email(email, EmailStatus.EXPIRED, now)
            await session.execute(
                delete(ProviderEvent).where(ProviderEvent.fingerprint.in_(events))
            )
            await session.execute(delete(QueuedEmail).where(QueuedEmail.id.in_(emails)))
            await session.execute(
                delete(ServiceRequestLimit).where(
                    tuple_(ServiceRequestLimit.service_client_id, ServiceRequestLimit.minute).in_(
                        [(client_id, minute) for client_id, minute in counters]
                    )
                )
            )
            await session.execute(delete(WorkerHeartbeat).where(WorkerHeartbeat.id.in_(heartbeats)))
        return MaintenanceResult(
            True, len(expired), len(emails), len(events), len(counters), len(heartbeats)
        )


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=["cleanup", "rotate"])
    parser.add_argument("--apply", action="store_true", help="Apply changes. Default is a dry run.")
    arguments = parser.parse_args()
    settings = get_settings()
    if arguments.apply and not settings.email_maintenance_enabled:
        parser.exit(1, "Set EMAIL_MAINTENANCE_ENABLED to apply maintenance changes.\n")
    if settings.app_environment == "test":
        parser.exit(1, "Run maintenance in development or production.\n")
    url = settings.database_url
    if settings.app_environment == "development":
        local_url = load_local_database_url("development")
        assert local_url is not None
        url = local_url.render_as_string(hide_password=False)
    engine = create_async_engine(url, hide_parameters=True, connect_args={"connect_timeout": 5})
    session_factory = async_sessionmaker(engine)
    try:
        async with session_factory() as session:
            if await session.scalar(text("SELECT current_database()")) != "logsbee_email":
                parser.exit(1, "Maintenance command requires the logsbee_email database.\n")
        job = EmailMaintenance(session_factory, settings)
        try:
            result = await job.run_batch(dry_run=not arguments.apply, task=arguments.task)
        except ValueError as error:
            parser.exit(1, f"Email maintenance could not complete. {error}.\n")
        logger.info(
            "maintenance_batch task=%s dry_run=%s result=%s",
            arguments.task,
            not arguments.apply,
            result,
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main(), loop_factory=create_event_loop)
