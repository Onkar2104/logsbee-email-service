"""Exercise the migrations, concurrency, notifications, and worker against local PostgreSQL."""

import asyncio
import base64
import hmac
import json
import logging
import secrets
from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from math import ceil
from time import perf_counter
from uuid import UUID, uuid4

import jwt
import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient, MockTransport, ReadTimeout, Request, Response
from psycopg import AsyncConnection
from sqlalchemy import create_engine, select, text, update
from sqlalchemy.engine import URL
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.schema import CreateSchema, DropSchema

from alembic import command
from app.api import authentication, provider_webhooks
from app.api.authentication import authenticate_service
from app.api.emails import EmailReadStatusData, get_email_queue
from app.core.delivery_failures import EmailFailureCode
from app.core.errors import ApiSuccess
from app.core.payload_encryption import PayloadEncryption
from app.core.settings import Settings, get_settings
from app.database.local_database import load_local_database_url
from app.database.session import get_database_session
from app.jobs.email_maintenance import MAINTENANCE_LOCK, EmailMaintenance
from app.main import create_app
from app.models import (
    EmailAttempt,
    ProviderEvent,
    QueuedEmail,
    ServiceClient,
    ServicePublicKey,
    ServiceRequestLimit,
    WorkerHeartbeat,
)
from app.models.email_queue import EmailPriority, EmailStatus
from app.providers.base import (
    EmailContent,
    EmailDeliveryResult,
    EmailProviderError,
    ProviderFailureKind,
)
from app.providers.mailjet import MailjetProvider
from app.providers.mock import MockEmailProvider
from app.services.email_queue import (
    QUEUE_CHANNEL,
    EmailClaim,
    EmailQueue,
    EmailSubmission,
    IdempotencyConflict,
    RetryPolicy,
)
from app.services.provider_health import ProviderHealth
from app.services.service_authentication import ServiceIdentity
from app.services.service_rate_limiter import ServiceRateLimiter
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
                ScriptDirectory.from_config(config).get_current_head()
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


async def test_embedded_api_processes_encrypted_queue_and_reports_ready(
    monkeypatch: pytest.MonkeyPatch,
    queue: EmailQueue,
    submission: EmailSubmission,
    test_schema: tuple[URL, str],
) -> None:
    import app.main as api_main

    url, schema = test_schema
    settings = Settings(
        _env_file=None,
        app_environment="test",
        database_url=url.update_query_dict(
            {"options": f"-c search_path={schema}"}
        ).render_as_string(hide_password=False),
        email_provider="mock",
        email_encryption_key=base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
        email_embedded_worker_enabled=True,
        email_worker_concurrency=2,
        email_worker_poll_seconds=0.05,
        email_worker_heartbeat_seconds=1,
    )
    monkeypatch.setattr(api_main, "get_settings", lambda: settings)
    monkeypatch.setattr(api_main, "session_factory", queue.sessions)
    monkeypatch.setattr(api_main, "engine", queue.sessions.kw["bind"])
    application = api_main.create_app()

    async def isolated_database_session() -> AsyncIterator[AsyncSession]:
        async with queue.sessions() as session:
            yield session

    application.dependency_overrides[get_database_session] = isolated_database_session
    async with application.router.lifespan_context(application):
        runtime = application.state.embedded_worker
        assert runtime.worker.queue.sessions is queue.sessions
        email_id = await submit(runtime.worker.queue, submission)
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://test"
        ) as client:
            async with asyncio.timeout(10):
                while True:
                    async with queue.sessions() as session:
                        email = await session.get(QueuedEmail, email_id)
                        if (
                            email is not None
                            and email.status == EmailStatus.ACCEPTED
                            and (await client.get("/ready")).status_code == 200
                        ):
                            assert email.payload is None
                            break
                    await asyncio.sleep(0.05)
    assert runtime.task.done()
    assert application.state.embedded_worker is None


async def test_failure_metadata_migration_preserves_existing_email_and_attempt(
    queue: EmailQueue, submission: EmailSubmission, test_schema: tuple[URL, str]
) -> None:
    email_id = await submit(queue, submission)
    claim = await queue.claim()
    assert claim is not None
    work = await queue.begin_attempt(claim, "mock")
    assert work is not None
    await queue.finish(claim, EmailDeliveryResult("mock", "existing-provider-id"))
    url, schema = test_schema
    engine = create_engine(url, hide_parameters=True)
    try:
        with engine.begin() as connection:
            connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            config = Config("alembic.ini")
            config.attributes["connection"] = connection
            command.downgrade(config, "0005_service_request_limits")
            command.upgrade(config, "head")
            command.check(config)
    finally:
        engine.dispose()

    async with queue.sessions() as session:
        email = await session.get_one(QueuedEmail, email_id)
        attempt = await session.get_one(EmailAttempt, work.attempt_id)
        assert email.status == EmailStatus.ACCEPTED and email.failure_code is None
        assert attempt.outcome == "accepted" and attempt.failure_code is None
        assert attempt.provider_message_id == "existing-provider-id"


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


async def test_batch_submission_preserves_order_replay_and_conflicts(
    queue: EmailQueue, submission: EmailSubmission
) -> None:
    second = replace(submission, idempotency_key="batch-second")
    async with queue.sessions.begin() as session:
        emails = await queue.submit_many(session, [submission, second, submission])
        assert emails[0].id == emails[2].id
        assert emails[0].id != emails[1].id
    async with queue.sessions.begin() as session:
        replay = await queue.submit_many(session, [second, submission])
        assert [email.id for email in replay] == [emails[1].id, emails[0].id]
    async with queue.sessions.begin() as session:
        with pytest.raises(IdempotencyConflict):
            await queue.submit_many(
                session,
                [second, replace(submission, priority=EmailPriority.HIGH)],
            )


async def test_batch_submission_rolls_back_when_delivery_window_is_invalid(
    queue: EmailQueue, submission: EmailSubmission
) -> None:
    invalid = replace(
        submission,
        idempotency_key="invalid-batch-window",
        scheduled_at=datetime.now(UTC) + timedelta(minutes=1),
        expires_at=datetime.now(UTC),
    )
    async with queue.sessions.begin() as session:
        with pytest.raises(ValueError):
            await queue.submit_many(session, [submission, invalid])
    async with queue.sessions() as session:
        assert (
            await session.scalar(
                select(QueuedEmail).where(QueuedEmail.idempotency_key == submission.idempotency_key)
            )
            is None
        )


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


async def test_retry_limit_and_cancel(
    queue: EmailQueue, submission: EmailSubmission, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="logsbee_email")
    email_id = await submit(queue, submission)
    for attempt in range(4):
        claim = await queue.claim()
        assert claim is not None and claim.email_id == email_id
        assert await queue.begin_attempt(claim, "mock") is not None
        await queue.finish(claim, ProviderFailureKind.RETRYABLE)
        if attempt < 3:
            await asyncio.sleep(0.02)
    assert await queue.claim() is None
    events = [event["event"] for event in structured_events(caplog)]
    assert events.count("email_retry_scheduled") == 3
    assert events.count("email_retry_exhausted") == 1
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
    queue: EmailQueue,
    submission: EmailSubmission,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="logsbee_email")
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
        assert email.failure_code == EmailFailureCode.EMAIL_EXPIRED
    assert [event["event"] for event in structured_events(caplog)] == ["email_expired"]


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


async def test_email_api_commits_idempotent_submissions_and_keeps_ownership(
    queue: EmailQueue,
    submission: EmailSubmission,
    caplog: pytest.LogCaptureFixture,
) -> None:
    identity = ServiceIdentity(
        "queue-test",
        "logsbee",
        frozenset({"email:send", "email:read", "email:manage"}),
        "queue-test",
        "test-key",
        submission.service_client_id,
    )

    async def database_session() -> AsyncIterator[AsyncSession]:
        async with queue.sessions() as session:
            yield session

    app = create_app()
    app.dependency_overrides[authenticate_service] = lambda: identity
    app.dependency_overrides[get_email_queue] = lambda: queue
    app.dependency_overrides[get_database_session] = database_session
    request = {
        "idempotency_key": "first-api-email",
        "recipient": "test@example.com",
        "template_name": "welcome",
    }
    prefix = "/api/v1/emails"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(f"{prefix}/send", json=request)
        assert response.status_code == 202
        email_id = response.json()["data"]["email_id"]
        duplicate = await client.post(f"{prefix}/send", json=request)
        assert duplicate.status_code == 202 and duplicate.json()["data"]["email_id"] == email_id
        conflict = await client.post(
            f"{prefix}/send", json={**request, "recipient": "other@example.com"}
        )
        assert conflict.status_code == 409 and conflict.json()["code"] == "CONFLICT"
        bulk = await client.post(
            f"{prefix}/bulk", json={"emails": [{**request, "idempotency_key": "second-api-email"}]}
        )
        assert bulk.status_code == 202
        page = await client.get(prefix, params={"limit": 1})
        cursor = page.json()["data"]["next_cursor"]
        second_page = await client.get(prefix, params={"cursor": cursor, "limit": 1})
        assert second_page.json()["data"]["emails"][0]["email_id"] == email_id
        other_product = replace(identity, product="docsbee")
        app.dependency_overrides[authenticate_service] = lambda: other_product
        assert (await client.get(f"{prefix}/{email_id}")).status_code == 404
        app.dependency_overrides[authenticate_service] = lambda: identity
        cancel = await client.post(f"{prefix}/{email_id}/cancel")
        assert cancel.status_code == 200 and cancel.json()["data"]["status"] == "cancelled"
        cancelled = [
            event for event in structured_events(caplog) if event["event"] == "email_cancelled"
        ]
        assert len(cancelled) == 1 and cancelled[0]["email_id"] == email_id
        assert (await client.post(f"{prefix}/{email_id}/retry")).status_code == 409
        schema = (await client.get("/openapi.json")).json()
        responses = schema["paths"][f"{prefix}/send"]["post"]["responses"]
        assert set(responses) >= {"202", "401", "403", "409", "422", "503"}


async def test_blocked_domain_never_contacts_provider_and_only_owner_can_read_failure(
    queue: EmailQueue,
    submission: EmailSubmission,
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider_requests: list[Request] = []

    def observe_provider(request: Request) -> Response:
        provider_requests.append(request)
        return Response(200, json={"id": "unexpected-provider-acceptance"})

    settings = get_settings().model_copy(update={"email_allowed_recipient_domains": ["gmail.com"]})
    provider = MailjetProvider("test-key", "test-secret", transport=MockTransport(observe_provider))
    worker = EmailWorker(settings, queue, provider)
    identity = ServiceIdentity(
        "queue-test",
        "logsbee",
        frozenset({"email:send", "email:read"}),
        "queue-test",
        "test-key",
        submission.service_client_id,
    )
    app = create_app()
    app.dependency_overrides[authenticate_service] = lambda: identity
    app.dependency_overrides[get_email_queue] = lambda: queue

    async def database_session() -> AsyncIterator[AsyncSession]:
        async with queue.sessions() as session:
            yield session

    app.dependency_overrides[get_database_session] = database_session
    recipient, otp = "private-recipient@example.com", "731729"
    payload = {
        "idempotency_key": "registration-domain-policy",
        "recipient": recipient,
        "template_name": "registration_otp",
        "variables": {"code": otp, "expires_in_minutes": 5},
        "expires_at": (datetime.now(UTC) + timedelta(minutes=4)).isoformat(),
    }
    base = "/api/v1/emails"
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            accepted = await client.post(f"{base}/send", json=payload)
            assert accepted.status_code == 202
            email_id = UUID(accepted.json()["data"]["email_id"])
            claim = await queue.claim()
            assert claim is not None and claim.email_id == email_id
            await worker.deliver_claim(claim)
            assert not provider_requests

            response = await client.get(f"{base}/{email_id}")
            assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
            data = ApiSuccess[EmailReadStatusData].model_validate(response.json()).data
            assert data.status is EmailStatus.FAILED
            assert data.failure is not None
            assert data.failure.code is EmailFailureCode.RECIPIENT_DOMAIN_BLOCKED
            assert data.failure.provider_code is None and data.failure.provider_http_status is None
            page = await client.get(base)
            assert page.json()["data"]["emails"][0]["failure"] == data.failure.model_dump(
                mode="json"
            )

            app.dependency_overrides[authenticate_service] = lambda: replace(
                identity, permissions=frozenset({"email:send"})
            )
            assert (await client.get(f"{base}/{email_id}")).status_code == 403
            replay = await client.post(f"{base}/send", json=payload)
            assert replay.status_code == 202 and "failure" not in replay.json()["data"]
            app.dependency_overrides[authenticate_service] = lambda: replace(
                identity, client_id=uuid4()
            )
            assert (await client.get(f"{base}/{email_id}")).status_code == 404
            assert (await client.get(base)).json()["data"]["emails"] == []
            assert recipient not in response.text and otp not in response.text
    finally:
        await provider.close()

    async with queue.sessions() as session:
        attempt = await session.scalar(
            select(EmailAttempt).where(EmailAttempt.email_id == email_id)
        )
        assert (
            attempt is not None
            and attempt.failure_code == EmailFailureCode.RECIPIENT_DOMAIN_BLOCKED
        )
    event = next(
        item
        for item in structured_events(caplog)
        if item["event"] == "email_recipient_domain_rejected"
    )
    assert event["recipient_domain"] == "example.com" and event["email_id"] == str(email_id)
    assert event["level"] == "WARNING" and event["provider"] == "mailjet"
    assert recipient not in caplog.text and otp not in caplog.text


@pytest.mark.parametrize(
    ("http_status", "returned_code", "failure_code", "email_status", "safe_code"),
    [
        (
            400,
            "unrecognized-secret-token",
            EmailFailureCode.PROVIDER_HTTP_ERROR,
            EmailStatus.FAILED,
            None,
        ),
        (
            401,
            "mj-0015",
            EmailFailureCode.PROVIDER_AUTHENTICATION_FAILED,
            EmailStatus.FAILED,
            "mj-0015",
        ),
        (429, None, EmailFailureCode.PROVIDER_RATE_LIMITED, EmailStatus.RETRYING, None),
        (503, None, EmailFailureCode.PROVIDER_HTTP_ERROR, EmailStatus.DELIVERY_UNKNOWN, None),
        (None, None, EmailFailureCode.PROVIDER_TIMEOUT, EmailStatus.DELIVERY_UNKNOWN, None),
    ],
)
async def test_worker_records_safe_provider_failures_and_preserves_delivery_policy(
    queue: EmailQueue,
    submission: EmailSubmission,
    caplog: pytest.LogCaptureFixture,
    http_status: int | None,
    returned_code: str | None,
    failure_code: EmailFailureCode,
    email_status: EmailStatus,
    safe_code: str | None,
) -> None:
    caplog.set_level(logging.INFO, logger="logsbee_email")
    private_error = "private@example.test 731729 raw-provider-body"

    def reject(request: Request) -> Response:
        if http_status is None:
            raise ReadTimeout(private_error, request=request)
        return Response(
            http_status, json={"ErrorCode": returned_code, "ErrorMessage": private_error}
        )

    provider = MailjetProvider("test-key", "test-secret", transport=MockTransport(reject))
    worker = EmailWorker(get_settings(), queue, provider)
    email_id = await submit(queue, submission)
    claim = await queue.claim()
    assert claim is not None
    try:
        await worker.deliver_claim(claim)
    finally:
        await provider.close()
    async with queue.sessions() as session:
        email = await session.get_one(QueuedEmail, email_id)
        attempt = await session.scalar(
            select(EmailAttempt).where(EmailAttempt.email_id == email_id)
        )
        assert attempt is not None and attempt.finished_at is not None
        assert email.status == email_status
        assert (
            attempt.failure_code,
            attempt.failure_http_status,
            attempt.failure_provider_code,
        ) == (failure_code, http_status, safe_code)
        assert (email.failure_code, email.failure_http_status, email.failure_provider_code) == (
            failure_code,
            http_status,
            safe_code,
        )
        response_failure = EmailReadStatusData.from_email(email).failure
        assert response_failure is not None
        assert (
            response_failure.code,
            response_failure.provider_http_status,
            response_failure.provider_code,
        ) == (failure_code, http_status, safe_code)
    events = structured_events(caplog)
    assert events[0]["event"] == "email_processing_started"
    failure_event = next(event for event in events if event.get("failure_code") == failure_code)
    assert failure_event.get("provider_http_status") == http_status
    assert failure_event.get("provider_code") == safe_code
    assert ("email_retry_scheduled" in {event["event"] for event in events}) == (
        email_status is EmailStatus.RETRYING
    )
    assert ("email_delivery_outcome_unknown" in {event["event"] for event in events}) == (
        email_status is EmailStatus.DELIVERY_UNKNOWN
    )
    for sensitive in (
        "private@example.test",
        "731729",
        "raw-provider-body",
        "unrecognized-secret-token",
        "test-secret",
    ):
        assert sensitive not in caplog.text


def structured_events(caplog: pytest.LogCaptureFixture) -> list[dict[str, object]]:
    return [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == "logsbee_email"
    ]


@pytest.mark.parametrize("failure", [ProviderFailureKind.RETRYABLE, ProviderFailureKind.AMBIGUOUS])
async def test_worker_fails_over_only_after_safe_failure(
    queue: EmailQueue,
    submission: EmailSubmission,
    failure: ProviderFailureKind,
) -> None:
    class FailingProvider(MockEmailProvider):
        provider_name = "failing"

        async def send_email(self, email_content: EmailContent) -> EmailDeliveryResult:
            raise EmailProviderError("synthetic failure", failure)

    backup = MockEmailProvider()
    worker = EmailWorker(get_settings(), queue, FailingProvider(), (backup,))
    email_id = await submit(queue, submission)
    claim = await queue.claim()
    assert claim is not None
    await worker.deliver_claim(claim)
    async with queue.sessions() as session:
        email = await session.get_one(QueuedEmail, email_id)
        attempts = list(
            await session.scalars(
                select(EmailAttempt)
                .where(EmailAttempt.email_id == email_id)
                .order_by(EmailAttempt.attempt_number)
            )
        )
    if failure == ProviderFailureKind.RETRYABLE:
        assert email.status == EmailStatus.ACCEPTED
        assert [attempt.provider for attempt in attempts] == ["failing", "mock"]
        assert len({attempt.id for attempt in attempts}) == 2
        assert len(backup.sent_emails) == 1
    else:
        assert email.status == EmailStatus.DELIVERY_UNKNOWN
        assert len(attempts) == 1 and not backup.sent_emails


async def test_provider_circuit_allows_only_one_probe(
    queue: EmailQueue, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="logsbee_email")
    health = ProviderHealth(queue.sessions, threshold=1, cooldown_seconds=0, probe_seconds=30)
    initial = await health.reserve("mock")
    assert initial is not None
    await health.record(initial, ProviderFailureKind.RETRYABLE)
    permits = await asyncio.gather(*(health.reserve("mock") for _ in range(5)))
    (probe,) = [permit for permit in permits if permit is not None]
    assert probe.probe_id is not None
    await health.record(initial, EmailDeliveryResult("mock", "stale"))
    assert await health.reserve("mock") is None
    await health.record(probe, EmailDeliveryResult("mock", "probe"))
    assert await health.reserve("mock") is not None
    transitions = [
        event["state"]
        for event in structured_events(caplog)
        if event["event"] == "email_provider_circuit_transition"
    ]
    assert transitions == ["open", "half_open", "closed"]


@pytest.mark.parametrize(
    ("provider", "expected_status"),
    [("mailjet", EmailStatus.ACCEPTED), ("brevo", EmailStatus.DELIVERED)],
)
async def test_authenticated_webhook_reconciles_ambiguous_provider_attempt(
    queue: EmailQueue,
    submission: EmailSubmission,
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    expected_status: EmailStatus,
) -> None:
    encryption_key = secrets.token_urlsafe(32) + "="
    queue.encryption = PayloadEncryption(encryption_key)
    settings = get_settings().model_copy(
        update={
            "email_encryption_key": encryption_key,
            "mailjet_webhook_username": "fixture-mailjet-user",
            "mailjet_webhook_password": "fixture-mailjet-password",
            "brevo_webhook_token": "fixture-brevo-token",
            "brevo_api_key": "",
        }
    )
    monkeypatch.setattr(provider_webhooks, "get_settings", lambda: settings)

    async def database_session() -> AsyncIterator[AsyncSession]:
        async with queue.sessions() as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_database_session] = database_session
    email_id = await submit(queue, submission)
    claim = await queue.claim()
    assert claim is not None
    work = await queue.begin_attempt(claim, provider)
    assert work is not None
    await queue.finish(claim, ProviderFailureKind.AMBIGUOUS, attempt_id=work.attempt_id)

    now = int(datetime.now(UTC).timestamp())
    payload: dict[str, object] = {"email": submission.content.recipients[0]}
    if provider == "mailjet":
        credentials = base64.b64encode(b"fixture-mailjet-user:fixture-mailjet-password").decode()
        authorization = f"Basic {credentials}"
        message_id_field = "MessageID"
        message_id: int | str = 123456789012345678
        payload.update(event="sent", time=now, CustomID=str(work.attempt_id))
    else:
        authorization = "Bearer fixture-brevo-token"
        message_id_field = "message-id"
        message_id = "<fixture-brevo-message@example.test>"
        payload.update(event="delivered", ts_event=now, tags=[f"logsbee-{work.attempt_id}"])
    payload[message_id_field] = message_id

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        path = f"/api/v1/webhooks/{provider}"
        unauthorized = await client.post(path, json=payload)
        assert unauthorized.status_code == 401
        headers = {"Authorization": authorization}
        first = await client.post(path, json=payload, headers=headers)
        assert first.status_code == 200 and first.json()["data"]["applied_events"] == 1
        replay = await client.post(path, json=payload, headers=headers)
        assert replay.status_code == 200 and replay.json()["data"]["applied_events"] == 0
        conflict = await client.post(
            path, json={**payload, message_id_field: "conflicting-id"}, headers=headers
        )
        assert conflict.status_code == 200 and conflict.json()["data"]["applied_events"] == 0

    async with queue.sessions() as session:
        email = await session.get_one(QueuedEmail, email_id)
        attempt = await session.get_one(EmailAttempt, work.attempt_id)
        events = list(
            await session.scalars(
                select(ProviderEvent).where(ProviderEvent.attempt_id == work.attempt_id)
            )
        )
        assert email.status == expected_status and email.attempt_count == 1
        assert email.payload is None
        assert attempt.outcome == expected_status
        assert attempt.provider_message_id == str(message_id).strip("<>")
        assert len(events) == 1


async def test_signed_webhook_reconciles_ambiguous_delivery_and_suppresses_recipient(
    queue: EmailQueue,
    submission: EmailSubmission,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    key = secrets.token_bytes(32)
    encryption_key = secrets.token_urlsafe(32) + "="
    queue.encryption = PayloadEncryption(encryption_key)
    settings = get_settings().model_copy(
        update={
            "email_encryption_key": encryption_key,
            "resend_webhook_secret": "whsec_" + base64.b64encode(key).decode(),
        }
    )
    monkeypatch.setattr(provider_webhooks, "get_settings", lambda: settings)

    async def database_session() -> AsyncIterator[AsyncSession]:
        async with queue.sessions() as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_database_session] = database_session
    email_id = await submit(queue, submission)
    claim = await queue.claim()
    assert claim is not None
    work = await queue.begin_attempt(claim, "resend")
    assert work is not None
    await queue.finish(claim, ProviderFailureKind.AMBIGUOUS, attempt_id=work.attempt_id)
    now = datetime.now(UTC)
    body = json.dumps(
        {
            "type": "email.bounced",
            "created_at": now.isoformat(),
            "data": {
                "email_id": "resend-test",
                "to": [submission.content.recipients[0]],
                "tags": {"logsbee_attempt": str(work.attempt_id)},
                "bounce": {"type": "Permanent"},
            },
        }
    ).encode()
    timestamp = str(int(now.timestamp()))
    signed = f"evt_test.{timestamp}.".encode() + body
    signature = base64.b64encode(hmac.digest(key, signed, "sha256")).decode()
    headers = {
        "svix-id": "evt_test",
        "svix-timestamp": timestamp,
        "svix-signature": f"v1,{signature}",
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        url = "/api/v1/webhooks/resend"
        assert (await client.post(url, content=body + b" ", headers=headers)).status_code == 401
        stale_timestamp = str(int(now.timestamp()) - 301)
        stale_signed = f"evt_test.{stale_timestamp}.".encode() + body
        stale_signature = base64.b64encode(hmac.digest(key, stale_signed, "sha256")).decode()
        stale_headers = {
            **headers,
            "svix-timestamp": stale_timestamp,
            "svix-signature": f"v1,{stale_signature}",
        }
        assert (await client.post(url, content=body, headers=stale_headers)).status_code == 401
        first = await client.post(url, content=body, headers=headers)
        assert first.status_code == 200 and first.json()["data"]["applied_events"] == 1
        replay = await client.post(url, content=body, headers=headers)
        assert replay.status_code == 200 and replay.json()["data"]["applied_events"] == 0
    async with queue.sessions() as session:
        first_email = await session.get_one(QueuedEmail, email_id)
        assert first_email.status == EmailStatus.BOUNCED
        assert first_email.failure_code == EmailFailureCode.PROVIDER_REPORTED_FAILURE
    second_email_id = await submit(queue, replace(submission, idempotency_key="suppressed"))
    second_claim = await queue.claim()
    assert second_claim is not None and second_claim.email_id == second_email_id
    assert await queue.begin_attempt(second_claim, "resend") is None
    async with queue.sessions() as session:
        second_email = await session.get_one(QueuedEmail, second_email_id)
        assert second_email.status == EmailStatus.FAILED and second_email.attempt_count == 0
        assert second_email.failure_code == EmailFailureCode.RECIPIENT_SUPPRESSED
    assert any(
        event["event"] == "email_recipient_suppressed" for event in structured_events(caplog)
    )


async def test_signed_requests_observe_rotation_revocation_and_activation(
    queue: EmailQueue,
    submission: EmailSubmission,
) -> None:
    def create_key(key_id: str) -> tuple[ServicePublicKey, str]:
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public_key = private_key.public_key().public_bytes(
            Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
        )
        now = datetime.now(UTC)
        token = jwt.encode(
            {
                "iss": "queue-test",
                "aud": "email-tests",
                "sub": "test-client",
                "product": "logsbee",
                "permissions": ["template:read"],
                "iat": now,
                "exp": now + timedelta(minutes=4),
            },
            private_key,
            algorithm="RS256",
            headers={"kid": key_id},
        )
        return ServicePublicKey(
            service_client_id=submission.service_client_id,
            key_id=key_id,
            public_key_pem=public_key.decode(),
            is_active=True,
            id=uuid4(),
        ), token

    async def database_session() -> AsyncIterator[AsyncSession]:
        async with queue.sessions() as session:
            yield session

    old_key, old_token = create_key("old-rsa-key")
    new_key, new_token = create_key("new-rsa-key")
    async with queue.sessions.begin() as session:
        service = await session.get_one(ServiceClient, submission.service_client_id)
        service.authorized_permissions = ["template:read"]
        session.add_all([old_key, new_key])
    api = create_app()
    api.dependency_overrides[get_database_session] = database_session
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:

        async def request(token: str) -> int:
            response = await client.get(
                "/api/v1/templates", headers={"Authorization": f"Bearer {token}"}
            )
            return response.status_code

        assert await request(old_token) == 200
        assert await request(new_token) == 200
        async with queue.sessions.begin() as session:
            await session.execute(
                update(ServicePublicKey)
                .where(ServicePublicKey.id == old_key.id)
                .values(revoked_at=datetime.now(UTC), is_active=False)
            )
        assert await request(old_token) == 403
        assert await request(new_token) == 200
        async with queue.sessions.begin() as session:
            service = await session.get_one(ServiceClient, submission.service_client_id)
            service.is_active = False
        assert await request(new_token) == 403


async def test_retention_dry_run_rotation_and_lock(
    queue: EmailQueue,
    submission: EmailSubmission,
) -> None:
    legacy_key = secrets.token_urlsafe(32) + "="
    rotation_key = secrets.token_urlsafe(32) + "="
    queue.encryption = PayloadEncryption(legacy_key)
    active_email = await submit(queue, submission)
    deleted_email = await submit(queue, replace(submission, idempotency_key="old-complete"))
    unknown_email = await submit(queue, replace(submission, idempotency_key="old-unknown"))
    expired_email = await submit(queue, replace(submission, idempotency_key="expired"))
    now = datetime.now(UTC)
    async with queue.sessions.begin() as session:
        stale = now - timedelta(days=91)
        for email_id, status in (
            (deleted_email, EmailStatus.DELIVERED),
            (unknown_email, EmailStatus.DELIVERY_UNKNOWN),
        ):
            await session.execute(
                update(QueuedEmail)
                .where(QueuedEmail.id == email_id)
                .values(status=status, updated_at=stale, payload=None)
            )
        await session.execute(
            update(QueuedEmail)
            .where(QueuedEmail.id == expired_email)
            .values(expires_at=now - timedelta(seconds=1))
        )
    settings = get_settings().model_copy(
        update={
            "email_encryption_key": legacy_key,
            "email_encryption_active_key_id": 2,
            "email_encryption_rotation_keys": f"2:{rotation_key}",
        }
    )
    maintenance = EmailMaintenance(queue.sessions, settings)
    async with queue.sessions.begin() as session:
        await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": MAINTENANCE_LOCK})
        assert not (await maintenance.run_batch(dry_run=False)).lock_acquired
    dry_run = await maintenance.run_batch(dry_run=True)
    assert dry_run.deleted_emails == 1 and dry_run.expired_payloads == 1
    async with queue.sessions() as session:
        assert await session.get(QueuedEmail, deleted_email) is not None
    assert (await maintenance.run_batch(dry_run=False)).deleted_emails == 1
    assert (await maintenance.run_batch(dry_run=False, task="rotate")).rotated_payloads == 1
    async with queue.sessions() as session:
        assert await session.get(QueuedEmail, deleted_email) is None
        assert await session.get(QueuedEmail, unknown_email) is not None
        expired = await session.get_one(QueuedEmail, expired_email)
        active = await session.get_one(QueuedEmail, active_email)
        assert expired.payload is None and expired.status == EmailStatus.EXPIRED
        assert active.payload is not None and active.payload[0] == 2
        rotated = PayloadEncryption.from_settings(settings)
        assert b"A synthetic email" in rotated.decrypt(active.id, active.payload)
        assert rotated.recipient_digest("a@example.test") == queue.encryption.recipient_digest(
            "a@example.test"
        )


async def test_service_rate_limit_is_shared_across_database_sessions(
    queue: EmailQueue,
    submission: EmailSubmission,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings().model_copy(update={"service_request_limit_per_minute": 2})
    monkeypatch.setattr(authentication, "get_settings", lambda: settings)

    async def consume_allowance() -> int:
        async with queue.sessions() as session:
            try:
                await authentication.consume_request_allowance(
                    session, submission.service_client_id
                )
            except HTTPException as error:
                assert error.headers is not None and "Retry-After" in error.headers
                return error.status_code
            return 200

    outcomes = await asyncio.gather(*(consume_allowance() for _ in range(4)))
    assert sorted(outcomes) == [200, 200, 429, 429]


@pytest.mark.parametrize("process_count", [2, 4])
async def test_service_rate_limit_leases_never_exceed_shared_cap_across_processes(
    queue: EmailQueue,
    submission: EmailSubmission,
    process_count: int,
) -> None:
    maximum = 19
    request_time = datetime.now(UTC)
    limiters = [ServiceRateLimiter() for _ in range(process_count)]

    async def consume(limiter: ServiceRateLimiter) -> int:
        async with queue.sessions() as session:
            try:
                await limiter.consume(
                    session,
                    submission.service_client_id,
                    maximum_requests=maximum,
                    now=request_time,
                )
            except HTTPException as error:
                assert error.status_code == 429
                assert error.headers is not None and "Retry-After" in error.headers
                return error.status_code
            return 200

    outcomes = await asyncio.gather(*(consume(limiter) for limiter in limiters for _ in range(12)))
    minute = request_time.replace(second=0, microsecond=0)
    async with queue.sessions() as session:
        reserved = await session.scalar(
            select(ServiceRequestLimit.request_count).where(
                ServiceRequestLimit.service_client_id == submission.service_client_id,
                ServiceRequestLimit.minute == minute,
            )
        )

    assert outcomes.count(200) == maximum
    assert outcomes.count(429) == process_count * 12 - maximum
    assert reserved == maximum


async def test_local_rate_limit_leases_amortize_hot_row_updates(
    queue: EmailQueue,
    submission: EmailSubmission,
) -> None:
    limiter = ServiceRateLimiter()
    maximum = 40
    request_time = datetime.now(UTC)

    async def consume() -> None:
        async with queue.sessions() as session:
            await limiter.consume(
                session,
                submission.service_client_id,
                maximum_requests=maximum,
                now=request_time,
            )

    await asyncio.gather(*(consume() for _ in range(maximum)))

    assert limiter.lease_acquisitions <= 10
    minute = request_time.replace(second=0, microsecond=0)
    async with queue.sessions() as session:
        reserved = await session.scalar(
            select(ServiceRequestLimit.request_count).where(
                ServiceRequestLimit.service_client_id == submission.service_client_id,
                ServiceRequestLimit.minute == minute,
            )
        )
    assert reserved == maximum


@pytest.mark.performance
@pytest.mark.parametrize("concurrency", [10, 50, 100])
async def test_email_api_concurrent_load(
    queue: EmailQueue,
    submission: EmailSubmission,
    concurrency: int,
) -> None:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private_key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
    permissions = ["email:send", "email:read", "metrics:read"]
    async with queue.sessions.begin() as session:
        service = await session.get_one(ServiceClient, submission.service_client_id)
        service.authorized_permissions = permissions
        session.add(
            ServicePublicKey(
                service_client_id=service.id,
                key_id="load-test-key",
                public_key_pem=pem.decode(),
                is_active=True,
            )
        )
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "iss": "queue-test",
            "aud": "email-tests",
            "sub": "benchmark",
            "product": "logsbee",
            "permissions": permissions,
            "iat": now,
            "exp": now + timedelta(minutes=4),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "load-test-key"},
    )

    async def database_session() -> AsyncIterator[AsyncSession]:
        async with queue.sessions() as session:
            yield session

    api = create_app()
    api.dependency_overrides[get_database_session] = database_session
    api.dependency_overrides[get_email_queue] = lambda: queue
    async with AsyncClient(
        transport=ASGITransport(app=api),
        base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    ) as client:

        async def submit_sample(index: int) -> tuple[str, float]:
            began = perf_counter()
            response = await client.post(
                "/api/v1/emails/send",
                json={
                    "recipient": "load@example.com",
                    "idempotency_key": f"load-{index}",
                    "template_name": "welcome",
                },
            )
            elapsed = (perf_counter() - began) * 1000
            assert response.status_code == 202
            return response.json()["data"]["email_id"], elapsed

        async def read_status(email_id: str) -> float:
            began = perf_counter()
            response = await client.get(f"/api/v1/emails/{email_id}")
            elapsed = (perf_counter() - began) * 1000
            assert response.status_code == 200
            return elapsed

        await submit_sample(-1)
        samples = await asyncio.gather(*(submit_sample(index) for index in range(concurrency)))
        requests = await asyncio.gather(*(read_status(email_id) for email_id, _ in samples))
        rank = ceil(0.95 * concurrency) - 1
        submission_p95 = sorted(sample[1] for sample in samples)[rank]
        status_p95 = sorted(requests)[rank]
        print(
            f"concurrency={concurrency} submission_p95_ms={submission_p95:.2f} "
            f"status_p95_ms={status_p95:.2f}"
        )
        metrics = await client.get("/metrics")
        assert metrics.status_code == 200
        assert "logsbee_email_http_duration_seconds" in metrics.text
        assert 'logsbee_email_rows{state="queued"}' in metrics.text
        assert "load@example.com" not in metrics.text and token not in metrics.text


@pytest.mark.performance
async def test_critical_delivery_uses_reserved_capacity_under_normal_load(
    queue: EmailQueue,
    submission: EmailSubmission,
) -> None:
    normal_started = asyncio.Event()
    release_normal = asyncio.Event()
    critical_accepted = asyncio.Event()

    class BlockingNormalProvider(MockEmailProvider):
        async def send_email(self, email_content: EmailContent) -> EmailDeliveryResult:
            if email_content.subject == "Critical OTP":
                critical_accepted.set()
                return await super().send_email(email_content)
            normal_started.set()
            await release_normal.wait()
            return await super().send_email(email_content)

    for index in range(10):
        await submit(queue, replace(submission, idempotency_key=f"existing-normal-{index}"))
    settings = get_settings().model_copy(
        update={
            "email_worker_poll_seconds": 0.05,
            "email_worker_concurrency": 2,
        }
    )
    worker = EmailWorker(settings, queue, BlockingNormalProvider())
    run = asyncio.create_task(worker.run())
    try:
        await asyncio.wait_for(normal_started.wait(), 4)
        started = perf_counter()
        await submit(
            queue,
            replace(
                submission,
                idempotency_key="critical-otp",
                priority=EmailPriority.CRITICAL,
                content=replace(submission.content, subject="Critical OTP"),
            ),
        )
        await asyncio.wait_for(critical_accepted.wait(), 4)
        print(f"critical_provider_start_ms={(perf_counter() - started) * 1000:.2f}")
        assert not release_normal.is_set()
    finally:
        worker.stop()
        release_normal.set()
        await asyncio.wait_for(run, 5)


async def test_notification_wakes_critical_lane_after_an_empty_claim(
    queue: EmailQueue,
    submission: EmailSubmission,
    test_schema: tuple[URL, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empty_claim = asyncio.Event()
    return_empty_claim = asyncio.Event()
    notification_received = asyncio.Event()
    provider_started = asyncio.Event()
    claim = queue.claim

    async def pause_empty_claim(*, critical_only: bool = False) -> EmailClaim | None:
        result = await claim(critical_only=critical_only)
        if critical_only and not empty_claim.is_set():
            assert result is None
            empty_claim.set()
            await return_empty_claim.wait()
        return result

    class ObservedWake(asyncio.Event):
        def set(self) -> None:
            super().set()
            notification_received.set()

    class ObservedProvider(MockEmailProvider):
        async def send_email(self, email_content: EmailContent) -> EmailDeliveryResult:
            provider_started.set()
            return await super().send_email(email_content)

    url, schema = test_schema
    listener_url = url.update_query_dict({"application_name": schema})
    settings = get_settings().model_copy(
        update={
            "database_url": listener_url.render_as_string(hide_password=False),
            "email_worker_poll_seconds": 3,
            "email_worker_concurrency": 2,
        }
    )
    worker = EmailWorker(settings, queue, ObservedProvider())
    monkeypatch.setattr(queue, "claim", pause_empty_claim)
    monkeypatch.setattr(worker, "wake", ObservedWake())
    listener = asyncio.create_task(worker.listen())
    delivery = asyncio.create_task(worker.deliver(critical_only=True))
    try:
        await asyncio.wait_for(empty_claim.wait(), 4)
        # Synchronize with the real LISTEN connection before committing the critical email.
        connection = await AsyncConnection.connect(
            url.set(drivername="postgresql").render_as_string(hide_password=False),
            autocommit=True,
        )
        async with connection:
            async with asyncio.timeout(4):
                while True:
                    cursor = await connection.execute(
                        "SELECT 1 FROM pg_stat_activity "
                        "WHERE application_name = %s AND query = %s AND state = 'idle'",
                        (schema, f"LISTEN {QUEUE_CHANNEL}"),
                    )
                    if await cursor.fetchone() is not None:
                        break
                    await asyncio.sleep(0.02)
        started = perf_counter()
        await submit(queue, replace(submission, priority=EmailPriority.CRITICAL))
        committed = perf_counter()
        try:
            await asyncio.wait_for(notification_received.wait(), 1)
        except TimeoutError:
            pytest.fail("Committed queue insert did not notify the listener")
        return_empty_claim.set()
        await asyncio.wait_for(provider_started.wait(), 4)
        provider_start = perf_counter()
        print(
            f"critical_submit_ms={(committed - started) * 1000:.2f} "
            f"critical_post_commit_provider_start_ms={(provider_start - committed) * 1000:.2f}"
        )
        assert provider_start - committed < 1
    finally:
        return_empty_claim.set()
        worker.stop()
        await asyncio.wait_for(asyncio.gather(listener, delivery), 5)
