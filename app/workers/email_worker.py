"""Process queued emails independently of the HTTP request path."""

import asyncio
import logging
import re
import signal
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from logging.handlers import QueueHandler, QueueListener
from queue import SimpleQueue
from time import monotonic, perf_counter
from uuid import uuid4

from psycopg import AsyncConnection, Error
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.delivery_failures import DeliveryFailure, EmailFailureCode
from app.core.event_loop import create_event_loop
from app.core.observability import log_event, logger
from app.core.payload_encryption import PayloadEncryption
from app.core.settings import Settings, get_settings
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

DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.ASCII)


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
        self.unavailable_operations: set[str] = set()
        self.last_heartbeat: float | None = None

    def stop(self) -> None:
        if not self.stopping.is_set():
            log_event("email_worker_shutdown_requested", worker_id=str(self.worker_id))
        self.stopping.set()
        self.wake.set()

    async def run(self) -> None:
        started = perf_counter()
        log_event(
            "email_worker_started",
            worker_id=str(self.worker_id),
            environment=self.settings.app_environment,
            providers=",".join(provider.provider_name for provider in self.providers),
            concurrency=self.settings.email_worker_concurrency,
            poll_seconds=self.settings.email_worker_poll_seconds,
            log_level=self.settings.log_level,
        )
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self.listen())
            tasks.create_task(self.maintain_queue())
            for index in range(self.settings.email_worker_concurrency):
                tasks.create_task(
                    self.deliver(
                        critical_only=index == 0 and self.settings.email_worker_concurrency > 1
                    )
                )
        log_event(
            "email_worker_stopped",
            worker_id=str(self.worker_id),
            duration_seconds=round(perf_counter() - started, 6),
        )

    def is_ready(self) -> bool:
        """Report recent successful queue maintenance, not merely task creation."""
        freshness = max(
            30.0,
            3 * self.settings.email_worker_heartbeat_seconds,
            3 * self.settings.email_worker_poll_seconds,
        )
        return (
            not self.stopping.is_set()
            and self.last_heartbeat is not None
            and monotonic() - self.last_heartbeat <= freshness
            and not {"maintain", "claim"}.intersection(self.unavailable_operations)
        )

    async def close(self) -> None:
        """Close every provider, even if an individual provider cleanup fails."""
        for provider in self.providers:
            try:
                await provider.close()
            except Exception:
                log_event(
                    "email_worker_provider_close_failed",
                    logging.WARNING,
                    worker_id=str(self.worker_id),
                    provider=provider.provider_name,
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
                    self.unavailable_operations.discard("listen")
                    while not self.stopping.is_set():
                        async for _ in listener.notifies(timeout=1, stop_after=1):
                            pending_wake = self.wake
                            self.wake = asyncio.Event()
                            pending_wake.set()
            except Error:
                self.report_database_failure("listen")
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
                    self.last_heartbeat = monotonic()
                    next_heartbeat = loop.time() + self.settings.email_worker_heartbeat_seconds
                self.unavailable_operations.discard("maintain")
            except SQLAlchemyError:
                self.report_database_failure("maintain")
            await wait_for_event(self.stopping, self.settings.email_worker_poll_seconds)

    async def deliver(self, *, critical_only: bool) -> None:
        while not self.stopping.is_set():
            # Keep the signal for this claim so a notification arriving before the
            # wait still causes another claim, even if the query returns no row.
            pending_wake = self.wake
            try:
                claim = await self.queue.claim(critical_only=critical_only)
                self.unavailable_operations.discard("claim")
                if claim is not None:
                    await self.deliver_claim(claim)
                    continue
            except SQLAlchemyError:
                self.report_database_failure("claim")
            await wait_for_event(pending_wake, self.settings.email_worker_poll_seconds)

    async def deliver_claim(self, claim: EmailClaim) -> None:
        started = perf_counter()
        log_event(
            "email_processing_started",
            worker_id=str(self.worker_id),
            email_id=str(claim.email_id),
        )
        done = asyncio.Event()
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self.renew_lease(claim, done))
            try:
                await self.try_providers(claim)
            except SQLAlchemyError:
                self.report_database_failure("process", claim=claim)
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
                blocked_domain = self.blocked_recipient_domain(content.recipients, provider)
                if blocked_domain is not None:
                    result: EmailDeliveryResult | DeliveryFailure = DeliveryFailure(
                        ProviderFailureKind.PERMANENT, EmailFailureCode.RECIPIENT_DOMAIN_BLOCKED
                    )
                else:
                    result = await self.send_with_provider(provider, content)
                    outcome = result.kind if isinstance(result, DeliveryFailure) else result
                keep_claim = await self.queue.finish(
                    claim,
                    result,
                    attempt_id=work.attempt_id,
                    allow_failover=index < len(self.providers) - 1,
                    rejected_domain=safe_recipient_domain(blocked_domain),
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
    ) -> EmailDeliveryResult | DeliveryFailure:
        started = perf_counter()
        try:
            async with asyncio.timeout(self.settings.email_provider_timeout_seconds * 4):
                return await provider.send_email(content)
        except EmailProviderError as error:
            return error.failure
        except TimeoutError:
            return DeliveryFailure(ProviderFailureKind.AMBIGUOUS, EmailFailureCode.PROVIDER_TIMEOUT)
        except Exception:
            return DeliveryFailure.from_kind(ProviderFailureKind.AMBIGUOUS)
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
                self.report_database_failure("renew_lease", claim=claim)

    def blocked_recipient_domain(
        self, recipients: tuple[str, ...], provider: EmailProvider
    ) -> str | None:
        domains = self.settings.email_allowed_recipient_domains
        if self.settings.app_environment == "development" and provider.provider_name != "mock":
            domains = domains or ["example.test"]
        if not domains:
            return None
        return next(
            (
                domain
                for recipient in recipients
                if (domain := recipient.rsplit("@", 1)[-1].lower()) not in domains
            ),
            None,
        )

    def report_database_failure(self, operation: str, *, claim: EmailClaim | None = None) -> None:
        # During an outage, log each idle-loop failure once until that operation succeeds.
        if claim is None:
            if operation in self.unavailable_operations:
                return
            self.unavailable_operations.add(operation)
        code = EmailFailureCode.QUEUE_DATABASE_ERROR
        fields = {"email_id": str(claim.email_id)} if claim is not None else {}
        log_event(
            "email_worker_database_error",
            logging.WARNING,
            worker_id=str(self.worker_id),
            operation=operation,
            failure_code=code.value,
            detail=code.detail,
            **fields,
        )


def safe_recipient_domain(domain: str | None) -> str | None:
    if domain is None or len(domain) > 253 or "." not in domain:
        return None
    if all(DNS_LABEL.fullmatch(label) for label in domain.split(".")):
        return domain
    return None


async def wait_for_event(event: asyncio.Event, timeout: float) -> bool:
    try:
        await asyncio.wait_for(event.wait(), timeout)
    except TimeoutError:
        return False
    return True


def create_worker(settings: Settings, sessions: async_sessionmaker[AsyncSession]) -> EmailWorker:
    """Construct the same worker for either deployment mode using its owner's pool."""
    encryption = PayloadEncryption.from_settings(settings)
    retry_policy = RetryPolicy(
        settings.email_max_retries,
        settings.email_retry_initial_seconds,
        settings.email_retry_max_seconds,
    )
    queue = EmailQueue(sessions, encryption, retry_policy, settings.email_worker_lease_seconds)
    provider, *backups = create_email_providers(settings)
    return EmailWorker(settings, queue, provider, tuple(backups))


@contextmanager
def worker_transport_log_guard() -> Iterator[None]:
    """Keep sensitive transport diagnostics out of both deployment modes' logs."""
    transports = [
        logging.getLogger(name) for name in ("httpx", "httpcore", "psycopg", "sqlalchemy")
    ]
    previous_levels = [transport.level for transport in transports]
    try:
        for transport in transports:
            transport.setLevel(logging.CRITICAL + 1)
        yield
    finally:
        for transport, level in zip(transports, previous_levels, strict=True):
            transport.setLevel(level)


async def main() -> None:
    from app.database.session import engine, session_factory

    settings = get_settings()
    if settings.email_embedded_worker_enabled:
        log_event(
            "email_worker_configuration_conflict",
            logging.ERROR,
            detail="Disable EMAIL_EMBEDDED_WORKER_ENABLED before starting a dedicated worker.",
        )
        raise RuntimeError("Dedicated worker cannot run in embedded mode")
    try:
        worker = create_worker(settings, session_factory)
        try:
            loop = asyncio.get_running_loop()
            for signum in (signal.SIGINT, signal.SIGTERM):
                signal.signal(signum, lambda *_: loop.call_soon_threadsafe(worker.stop))
            await worker.run()
        finally:
            await worker.close()
    finally:
        await engine.dispose()


def run_worker() -> None:
    """Send structured worker output to stderr without blocking the event loop."""
    records: SimpleQueue[logging.LogRecord] = SimpleQueue()
    stream = logging.StreamHandler()
    stream.setFormatter(logging.Formatter("%(message)s"))
    listener = QueueListener(records, stream)
    handler = QueueHandler(records)
    logger.addHandler(handler)
    logger.propagate = False
    listener.start()
    try:
        logger.setLevel(get_settings().log_level)
        with worker_transport_log_guard():
            asyncio.run(main(), loop_factory=create_event_loop)
    except Exception:
        log_event(
            "email_worker_failed",
            logging.ERROR,
            detail="The worker could not start or stopped unexpectedly.",
        )
        raise SystemExit(1) from None
    finally:
        logger.removeHandler(handler)
        listener.stop()


if __name__ == "__main__":
    run_worker()
