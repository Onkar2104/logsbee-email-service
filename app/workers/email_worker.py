"""Process queued emails in a separate process with no HTTP listener."""

import asyncio
import logging
import signal
from dataclasses import replace
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from psycopg import AsyncConnection, Error
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from app.core.event_loop import create_event_loop
from app.core.observability import log_event
from app.core.payload_encryption import PayloadEncryption
from app.core.settings import Settings, get_settings
from app.database.session import engine, session_factory
from app.providers.base import (
    EmailContent,
    EmailDeliveryResult,
    EmailProvider,
    EmailProviderError,
    ProviderFailureKind,
)
from app.providers.factory import create_email_providers
from app.services.email_queue import QUEUE_CHANNEL, EmailClaim, EmailQueue, RetryPolicy
from app.services.provider_health import ProviderHealth

logger = logging.getLogger(__name__)


class EmailWorker:
    def __init__(
        self,
        settings: Settings,
        queue: EmailQueue,
        provider: EmailProvider,
        fallback_providers: tuple[EmailProvider, ...] = (),
    ) -> None:
        self.settings = settings
        self.queue = queue
        self.provider = provider
        self.providers = (provider, *fallback_providers)
        self.health = ProviderHealth(
            queue.sessions,
            settings.email_provider_failure_threshold,
            settings.email_provider_cooldown_seconds,
            settings.email_provider_timeout_seconds * 4 + 5,
        )
        self.worker_id = uuid4()
        self.stopping = asyncio.Event()
        self.wake = asyncio.Event()

    def stop(self) -> None:
        self.stopping.set()
        self.wake.set()

    async def run(self) -> None:
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self.listen())
            tasks.create_task(self.maintain_queue())
            for index in range(self.settings.email_worker_concurrency):
                tasks.create_task(
                    self.deliver(
                        critical_only=index == 0 and self.settings.email_worker_concurrency > 1
                    )
                )

    async def listen(self) -> None:
        url = make_url(self.settings.database_url).set(drivername="postgresql")
        connection_url = url.render_as_string(hide_password=False)
        while not self.stopping.is_set():
            try:
                async with await AsyncConnection.connect(
                    connection_url, autocommit=True, connect_timeout=5
                ) as listener:
                    await listener.execute(f"LISTEN {QUEUE_CHANNEL}")
                    while not self.stopping.is_set():
                        async for _ in listener.notifies(timeout=1, stop_after=1):
                            pending_wake = self.wake
                            self.wake = asyncio.Event()
                            pending_wake.set()
            except Error:
                logger.warning("queue_listener_unavailable")
                await wait_for_event(self.stopping, self.settings.email_worker_poll_seconds)

    async def maintain_queue(self) -> None:
        loop = asyncio.get_running_loop()
        next_heartbeat = loop.time()
        while not self.stopping.is_set():
            try:
                await self.queue.recover()
                if loop.time() >= next_heartbeat:
                    await self.queue.heartbeat(
                        self.worker_id, self.settings.email_worker_concurrency
                    )
                    next_heartbeat = loop.time() + self.settings.email_worker_heartbeat_seconds
            except SQLAlchemyError:
                logger.warning("queue_maintenance_unavailable")
            await wait_for_event(self.stopping, self.settings.email_worker_poll_seconds)

    async def deliver(self, *, critical_only: bool) -> None:
        while not self.stopping.is_set():
            # Keep the signal for this claim so a notification arriving before the
            # wait still causes another claim, even if the query returns no row.
            pending_wake = self.wake
            try:
                claim = await self.queue.claim(critical_only=critical_only)
                if claim is not None:
                    await self.deliver_claim(claim)
                    continue
            except SQLAlchemyError:
                logger.warning("queue_delivery_database_unavailable")
            await wait_for_event(pending_wake, self.settings.email_worker_poll_seconds)

    async def deliver_claim(self, claim: EmailClaim) -> None:
        started = perf_counter()
        done = asyncio.Event()
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self.renew_lease(claim, done))
            try:
                await self.try_providers(claim)
            except SQLAlchemyError:
                logger.warning("queue_delivery_database_unavailable")
            finally:
                done.set()
                if self.settings.performance_timing_enabled:
                    log_event(
                        "worker_claim",
                        email_id=str(claim.email_id),
                        duration_seconds=round(perf_counter() - started, 6),
                    )

    async def try_providers(self, claim: EmailClaim) -> None:
        for index, provider in enumerate(self.providers):
            permit = await self.health.reserve(provider.provider_name)
            if permit is None:
                continue
            outcome: EmailDeliveryResult | ProviderFailureKind | None = None
            try:
                try:
                    work = await self.queue.begin_attempt(claim, provider.provider_name)
                except ValueError:
                    await self.queue.fail_unreadable_claim(claim)
                    return
                if work is None:
                    return
                began_at = datetime.now(UTC)
                content = replace(
                    work.content, expires_at=work.expires_at, attempt_id=work.attempt_id
                )
                if not self.recipients_allowed(content.recipients, provider):
                    result: EmailDeliveryResult | ProviderFailureKind = (
                        ProviderFailureKind.PERMANENT
                    )
                else:
                    result = await self.send_with_provider(provider, content)
                    outcome = result
                keep_claim = await self.queue.finish(
                    claim,
                    result,
                    attempt_id=work.attempt_id,
                    allow_failover=index < len(self.providers) - 1,
                )
                if self.settings.performance_timing_enabled:
                    finished_at = datetime.now(UTC)
                    log_event(
                        "email_attempt_finished",
                        email_id=str(claim.email_id),
                        provider=provider.provider_name,
                        queue_wait_seconds=max(0.0, (began_at - work.available_at).total_seconds()),
                        elapsed_since_submission_seconds=(
                            finished_at - work.queued_at
                        ).total_seconds(),
                    )
            finally:
                await self.health.record(permit, outcome)
            if not keep_claim:
                return
        await self.queue.defer_claim(claim)

    async def send_with_provider(
        self,
        provider: EmailProvider,
        content: EmailContent,
    ) -> EmailDeliveryResult | ProviderFailureKind:
        started = perf_counter()
        try:
            async with asyncio.timeout(self.settings.email_provider_timeout_seconds * 4):
                return await provider.send_email(content)
        except EmailProviderError as error:
            return error.kind
        except Exception:
            logger.warning("provider_delivery_outcome_unknown")
            return ProviderFailureKind.AMBIGUOUS
        finally:
            if self.settings.performance_timing_enabled:
                log_event(
                    "provider_attempt",
                    provider=provider.provider_name,
                    duration_seconds=round(perf_counter() - started, 6),
                )

    async def renew_lease(self, claim: EmailClaim, done: asyncio.Event) -> None:
        interval = self.settings.email_worker_lease_seconds / 3
        while not await wait_for_event(done, interval):
            try:
                await self.queue.renew(claim)
            except SQLAlchemyError:
                logger.warning("queue_lease_renewal_unavailable")

    def recipients_allowed(self, recipients: tuple[str, ...], provider: EmailProvider) -> bool:
        domains = self.settings.email_allowed_recipient_domains
        if self.settings.app_environment == "development" and provider.provider_name != "mock":
            domains = domains or ["example.test"]
        return not domains or all(
            recipient.rsplit("@", 1)[-1].lower() in domains for recipient in recipients
        )


async def wait_for_event(event: asyncio.Event, timeout: float) -> bool:
    try:
        await asyncio.wait_for(event.wait(), timeout)
    except TimeoutError:
        return False
    return True


async def main() -> None:
    settings = get_settings()
    encryption = PayloadEncryption.from_settings(settings)
    retry_policy = RetryPolicy(
        settings.email_max_retries,
        settings.email_retry_initial_seconds,
        settings.email_retry_max_seconds,
    )
    queue = EmailQueue(
        session_factory, encryption, retry_policy, settings.email_worker_lease_seconds
    )
    provider, *backups = create_email_providers(settings)
    worker = EmailWorker(settings, queue, provider, tuple(backups))
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: loop.call_soon_threadsafe(worker.stop))
    try:
        await worker.run()
    finally:
        for configured in worker.providers:
            await configured.close()
        await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main(), loop_factory=create_event_loop)
