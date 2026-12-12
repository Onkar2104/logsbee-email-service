"""Exercise the migrations, concurrency, notifications, and worker against local PostgreSQL."""

import asyncio
import secrets
from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from alembic.config import Config
from psycopg import AsyncConnection
from sqlalchemy import create_engine, select, text, update
from sqlalchemy.engine import URL
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.schema import CreateSchema, DropSchema

from alembic import command
from app.core.payload_encryption import PayloadEncryption
from app.core.settings import get_settings
from app.database.local_database import load_local_database_url
from app.models import QueuedEmail, ServiceClient, WorkerHeartbeat
from app.models.email_queue import EmailPriority, EmailStatus
from app.providers.base import EmailContent, ProviderFailureKind
from app.providers.mock import MockEmailProvider
from app.services.email_queue import (
    QUEUE_CHANNEL,
    EmailQueue,
    EmailSubmission,
    IdempotencyConflict,
    RetryPolicy,
)
from app.workers.email_worker import EmailWorker

pytestmark = pytest.mark.postgres


@pytest.fixture
def test_schema(request: pytest.FixtureRequest) -> Iterator[tuple[URL, str]]:
    url = load_local_database_url("test", required=False)
    if url is None:
        if request.config.getoption("--require-postgres"):
            pytest.fail(
                "Configure TEST_DATABASE_URL in env/.env.test or in the process environment"
            )
        pytest.skip("TEST_DATABASE_URL is not configured")
    schema = f"email_test_{uuid4().hex}"
    engine = create_engine(url, connect_args={"connect_timeout": 5}, hide_parameters=True)
    try:
        with engine.begin() as connection:
            assert connection.scalar(text("SELECT current_database()")) == "logsbee_email_test"
            connection.execute(CreateSchema(schema))
            connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            config = Config("alembic.ini")
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == (
                "0002_email_queue"
            )
    except SQLAlchemyError as error:
        engine.dispose()
        pytest.fail(f"PostgreSQL test setup failed ({type(error).__name__})", pytrace=False)
    try:
        yield url, schema
    finally:
        with engine.begin() as connection:
            assert connection.scalar(text("SELECT current_database()")) == "logsbee_email_test"
            connection.execute(DropSchema(schema, cascade=True))
        engine.dispose()


@pytest.fixture
async def queue(test_schema: tuple[URL, str]) -> AsyncIterator[EmailQueue]:
    url, schema = test_schema
    engine = create_async_engine(url, connect_args={"options": f"-c search_path={schema}"})
    try:
        yield EmailQueue(
            async_sessionmaker(engine, expire_on_commit=False),
            PayloadEncryption(secrets.token_urlsafe(32) + "="),
            RetryPolicy(max_retries=3, initial_seconds=0.01, max_seconds=0.01),
            lease_seconds=10,
        )
    finally:
        await engine.dispose()


@pytest.fixture
async def submission(queue: EmailQueue) -> EmailSubmission:
    client = ServiceClient(
        service_name="queue-test",
        token_issuer="queue-test",
        token_audience="email-tests",
        authorized_products=["logsbee"],
        authorized_permissions=["email:send"],
    )
    async with queue.sessions.begin() as session:
        session.add(client)
    return EmailSubmission(
        client.id,
        "logsbee",
        "queue-test",
        EmailContent(
            ("recipient@example.test",),
            "Queue test",
            "sender@example.test",
            "Test",
            text_body="A synthetic email",
        ),
    )


async def submit(queue: EmailQueue, submission: EmailSubmission) -> UUID:
    async with queue.sessions.begin() as session:
        email = await queue.submit(session, submission)
        assert email.payload is not None and b"A synthetic email" not in email.payload
        return email.id


async def test_idempotency_and_skip_locked(queue: EmailQueue, submission: EmailSubmission) -> None:
    normal_email, duplicate = await asyncio.gather(
        submit(queue, submission), submit(queue, submission)
    )
    assert normal_email == duplicate
    async with queue.sessions.begin() as session:
        with pytest.raises(IdempotencyConflict):
            await queue.submit(session, replace(submission, priority=EmailPriority.HIGH))
    critical_email = await submit(
        queue, replace(submission, idempotency_key="critical", priority=EmailPriority.CRITICAL)
    )
    async with queue.sessions.begin() as session:
        await session.execute(
            select(QueuedEmail).where(QueuedEmail.id == critical_email).with_for_update()
        )
        claimed = await asyncio.wait_for(queue.claim(), 2)
        assert claimed is not None and claimed.email_id == normal_email
        assert await queue.claim(critical_only=True) is None
    claimed = await queue.claim(critical_only=True)
    assert claimed is not None and claimed.email_id == critical_email


async def test_abandoned_attempt_is_not_resent(
    queue: EmailQueue, submission: EmailSubmission
) -> None:
    email_id = await submit(queue, submission)
    claim = await queue.claim()
    assert claim is not None
    past = datetime.now(UTC) - timedelta(seconds=1)
    async with queue.sessions.begin() as session:
        await session.execute(update(QueuedEmail).values(lease_expires_at=past))
    await queue.recover()
    recovered = await queue.claim()
    assert recovered is not None and recovered.lease_id != claim.lease_id
    assert await queue.begin_attempt(recovered, "mock") is not None
    async with queue.sessions.begin() as session:
        await session.execute(update(QueuedEmail).values(lease_expires_at=past))
    await queue.recover()
    assert await queue.claim() is None
    async with queue.sessions() as session:
        email = await session.get_one(QueuedEmail, email_id)
        assert email.status == EmailStatus.DELIVERY_UNKNOWN and email.payload is None


async def test_retry_limit_and_cancel(queue: EmailQueue, submission: EmailSubmission) -> None:
    email_id = await submit(queue, submission)
    for attempt in range(4):
        claim = await queue.claim()
        assert claim is not None and claim.email_id == email_id
        assert await queue.begin_attempt(claim, "mock") is not None
        await queue.finish(claim, ProviderFailureKind.RETRYABLE)
        if attempt < 3:
            await asyncio.sleep(0.02)
    assert await queue.claim() is None
    cancelled_id = await submit(queue, replace(submission, idempotency_key="cancel"))
    async with queue.sessions.begin() as session:
        email = await session.get_one(QueuedEmail, email_id)
        assert email.status == EmailStatus.FAILED and email.attempt_count == 4
        assert not await queue.cancel(session, cancelled_id, "docsbee")
        assert await queue.cancel(session, cancelled_id, "logsbee")
    assert await queue.claim() is None


async def test_notify_after_commit(
    queue: EmailQueue,
    submission: EmailSubmission,
    test_schema: tuple[URL, str],
) -> None:
    url = test_schema[0].set(drivername="postgresql")
    async with await AsyncConnection.connect(
        url.render_as_string(hide_password=False), autocommit=True
    ) as listener:
        await listener.execute(f"LISTEN {QUEUE_CHANNEL}")
        async with queue.sessions.begin() as session:
            await queue.submit(session, submission)
            assert [item async for item in listener.notifies(timeout=0.05, stop_after=1)] == []
        notifications = [item async for item in listener.notifies(timeout=2, stop_after=1)]
        assert len(notifications) == 1 and notifications[0].channel == QUEUE_CHANNEL


async def test_queue_discards_payload_if_claim_expires_before_delivery(
    queue: EmailQueue, submission: EmailSubmission,
) -> None:
    email_id = await submit(queue, submission)
    claim = await queue.claim()
    assert claim is not None
    async with queue.sessions.begin() as session:
        await session.execute(
            update(QueuedEmail)
            .where(QueuedEmail.id == email_id)
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    assert await queue.begin_attempt(claim, "mock") is None
    async with queue.sessions() as session:
        email = await session.get_one(QueuedEmail, email_id)
        assert email.status == EmailStatus.EXPIRED and email.payload is None
        assert email.attempt_count == 0


async def test_worker_polls_scheduled_email_and_records_heartbeat(
    queue: EmailQueue,
    submission: EmailSubmission,
) -> None:
    settings = get_settings().model_copy(
        update={
            "email_worker_poll_seconds": 0.05,
            "email_worker_concurrency": 2,
        }
    )
    provider = MockEmailProvider()
    worker = EmailWorker(settings, queue, provider)
    email_id = await submit(
        queue,
        replace(
            submission,
            scheduled_at=datetime.now(UTC) + timedelta(seconds=0.2),
        ),
    )
    assert await queue.claim() is None
    # Exercise fallback polling without a listener.
    delivery = asyncio.create_task(worker.deliver(critical_only=False))
    maintenance = asyncio.create_task(worker.maintain_queue())
    try:
        async with asyncio.timeout(4):
            while True:
                async with queue.sessions() as session:
                    email = await session.get_one(QueuedEmail, email_id)
                    heartbeat = await session.get(WorkerHeartbeat, worker.worker_id)
                if email.status == EmailStatus.ACCEPTED and heartbeat is not None:
                    assert email.payload is None and len(provider.sent_emails) == 1
                    break
                await asyncio.sleep(0.05)
    finally:
        worker.stop()
        await asyncio.gather(delivery, maintenance)
