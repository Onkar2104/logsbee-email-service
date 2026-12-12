"""Process queued emails in a separate process with no HTTP listener."""

import asyncio
import logging
import signal
from dataclasses import replace
from uuid import uuid4

from psycopg import AsyncConnection, Error
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from app.core.event_loop import create_event_loop
from app.core.payload_encryption import PayloadEncryption
from app.core.settings import Settings, get_settings
from app.database.session import engine, session_factory
from app.providers.base import (
    EmailDeliveryResult,
    EmailProvider,
    EmailProviderError,
    ProviderFailureKind,
)
from app.providers.factory import create_email_provider
from app.services.email_queue import QUEUE_CHANNEL, EmailClaim, EmailQueue, RetryPolicy

logger = logging.getLogger(__name__)


class EmailWorker:
    def __init__(self, settings: Settings, queue: EmailQueue, provider: EmailProvider) -> None:
        self.settings = settings
        self.queue = queue
        self.provider = provider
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
                            self.wake.set()
                            self.wake.clear()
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
            try:
                claim = await self.queue.claim(critical_only=critical_only)
                if claim is not None:
                    await self.deliver_claim(claim)
                    continue
            except SQLAlchemyError:
                logger.warning("queue_delivery_database_unavailable")
            await wait_for_event(self.wake, self.settings.email_worker_poll_seconds)

    async def deliver_claim(self, claim: EmailClaim) -> None:
        try:
            work = await self.queue.begin_attempt(claim, self.provider.provider_name)
        except ValueError:
            await self.queue.fail_unreadable_claim(claim)
            return
        if work is None:
            return
        done = asyncio.Event()
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self.renew_lease(claim, done))
            outcome: EmailDeliveryResult | ProviderFailureKind
            try:
                content = replace(work.content, expires_at=work.expires_at)
                if not self.recipients_allowed(content.recipients):
                    raise EmailProviderError(
                        "Recipient is outside the allowlist", ProviderFailureKind.PERMANENT
                    )
                async with asyncio.timeout(self.settings.email_provider_timeout_seconds * 4):
                    outcome = await self.provider.send_email(content)
            except EmailProviderError as error:
                outcome = error.kind
            except Exception:
                outcome = ProviderFailureKind.AMBIGUOUS
                logger.warning("provider_delivery_outcome_unknown")
            finally:
                done.set()
        await self.queue.finish(claim, outcome)

    async def renew_lease(self, claim: EmailClaim, done: asyncio.Event) -> None:
        interval = self.settings.email_worker_lease_seconds / 3
        while not await wait_for_event(done, interval):
            try:
                await self.queue.renew(claim)
            except SQLAlchemyError:
                logger.warning("queue_lease_renewal_unavailable")

    def recipients_allowed(self, recipients: tuple[str, ...]) -> bool:
        domains = self.settings.email_allowed_recipient_domains
        if self.settings.app_environment == "development" and self.provider.provider_name != "mock":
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
    encryption = PayloadEncryption(settings.email_encryption_key)
    retry_policy = RetryPolicy(
        settings.email_max_retries,
        settings.email_retry_initial_seconds,
        settings.email_retry_max_seconds,
    )
    queue = EmailQueue(
        session_factory, encryption, retry_policy, settings.email_worker_lease_seconds
    )
    provider = create_email_provider(settings)
    worker = EmailWorker(settings, queue, provider)
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: loop.call_soon_threadsafe(worker.stop))
    try:
        await worker.run()
    finally:
        await provider.close()
        await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main(), loop_factory=create_event_loop)
