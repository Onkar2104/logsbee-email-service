"""Embedded worker configuration and lifecycle tests without live services."""

import asyncio
import logging
import signal
from time import monotonic
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

import app.main as api_main
from app.core.settings import Settings, get_settings
from app.database import session as database_session
from app.providers.mock import MockEmailProvider
from app.workers import email_worker, embedded
from app.workers.email_worker import EmailWorker

TEST_KEY = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="


def settings_for_test(enabled: bool = True) -> Settings:
    return Settings(
        _env_file=None,
        app_environment="test",
        email_provider="mock",
        email_encryption_key=TEST_KEY,
        email_embedded_worker_enabled=enabled,
        email_worker_poll_seconds=0.05,
    )


def fake_api(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> tuple[FastAPI, AsyncMock]:
    monkeypatch.setattr(api_main, "get_settings", lambda: settings)
    dispose = AsyncMock()
    monkeypatch.setattr(api_main, "engine", SimpleNamespace(dispose=dispose))
    application = api_main.create_app()
    application.dependency_overrides[database_session.get_database_session] = lambda: AsyncMock(
        scalar=AsyncMock(return_value="queued_emails")
    )
    return application, dispose


def test_embedded_worker_is_opt_in_and_test_profile_is_isolated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("EMAIL_EMBEDDED_WORKER_ENABLED", raising=False)
    assert Settings(_env_file=None).email_embedded_worker_enabled is False
    monkeypatch.setenv("EMAIL_EMBEDDED_WORKER_ENABLED", "true")
    assert Settings(_env_file=None).email_embedded_worker_enabled is True
    get_settings.cache_clear()
    try:
        assert get_settings().app_environment == "test"
        assert get_settings().email_embedded_worker_enabled is False
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize(
    ("url", "key", "provider"),
    [
        ("postgresql+psycopg://db.example.test/logsbee_email?sslmode=require", TEST_KEY, "mailjet"),
        ("postgresql+psycopg://db.example.test/logsbee_email?sslmode=verify-full", "", "mailjet"),
        (
            "postgresql+psycopg://db.example.test/logsbee_email?sslmode=verify-full",
            TEST_KEY,
            "mock",
        ),
    ],
)
def test_embedded_mode_does_not_bypass_production_validation(
    url: str, key: str, provider: str
) -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            app_environment="production",
            database_url=url,
            email_encryption_key=key,
            email_provider=provider,
            database_allow_render_private_tls=False,
            email_embedded_worker_enabled=True,
        )


def test_embedded_production_accepts_explicit_render_private_tls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("PGHOSTADDR", "PGSERVICE", "PGSSLROOTCERT", "PGPORT"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(
        _env_file=None,
        app_environment="production",
        database_url="postgresql+psycopg://dpg-example123-a/logsbee_email?sslmode=require",
        database_allow_render_private_tls=True,
        email_encryption_key=TEST_KEY,
        email_provider="mailjet",
        email_embedded_worker_enabled=True,
        email_failover_enabled=False,
    )
    assert settings.email_embedded_worker_enabled
    assert settings.database_url.endswith("?sslmode=require")


async def test_disabled_api_does_not_construct_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    application, dispose = fake_api(monkeypatch, settings_for_test(False))
    factory = Mock(side_effect=AssertionError("must not construct a worker"))
    monkeypatch.setattr(embedded, "create_worker", factory)
    async with application.router.lifespan_context(application):
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://test"
        ) as c:
            assert (await c.get("/ready")).status_code == 200
        assert application.state.embedded_worker is None
    factory.assert_not_called()
    dispose.assert_not_awaited()


async def test_enabled_api_lifecycle_readiness_and_shared_pool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = settings_for_test()
    application, dispose = fake_api(monkeypatch, settings)
    worker = EmailWorker(settings, Mock(), MockEmailProvider())
    started = asyncio.Event()
    events: list[str] = []

    async def run() -> None:
        started.set()
        await worker.stopping.wait()
        events.append("run_finished")

    async def close() -> None:
        events.append("provider_closed")

    async def dispose_pool() -> None:
        events.append("pool_disposed")

    monkeypatch.setattr(worker, "run", run)
    monkeypatch.setattr(worker.providers[0], "close", close)
    dispose.side_effect = dispose_pool
    factory = Mock(return_value=worker)
    monkeypatch.setattr(embedded, "create_worker", factory)
    signal_handler = Mock(side_effect=AssertionError("ASGI owns the signals"))
    # Regression: API lifespan used to return early if logging was already configured.
    handler = logging.NullHandler()
    api_main.logger.addHandler(handler)
    try:
        with monkeypatch.context() as signal_patch:
            signal_patch.setattr(signal, "signal", signal_handler)
            async with application.router.lifespan_context(application):
                await asyncio.wait_for(started.wait(), 1)
                async with AsyncClient(
                    transport=ASGITransport(app=application), base_url="http://test"
                ) as client:
                    assert (await client.get("/health")).status_code == 200
                    assert (await client.get("/ready")).status_code == 503
                    worker.last_heartbeat = monotonic()
                    result = await client.get("/ready")
                    assert result.status_code == 200
                    assert result.json() == {"status": "ok", "service": "logsbee-email-service"}
                    worker.unavailable_operations.add("listen")
                    assert (await client.get("/ready")).status_code == 200  # polling fallback
                    worker.unavailable_operations.add("claim")
                    assert (await client.get("/ready")).status_code == 503
                    worker.unavailable_operations.discard("claim")
                    worker.last_heartbeat = monotonic() - 500
                    assert (await client.get("/ready")).status_code == 503
                    worker.last_heartbeat = monotonic()
                    assert (await client.get("/ready")).status_code == 200
                dispose.assert_not_awaited()
                factory.assert_called_once_with(settings, api_main.session_factory)
    finally:
        api_main.logger.removeHandler(handler)
    signal_handler.assert_not_called()
    assert application.state.embedded_worker is None
    assert events == ["run_finished", "provider_closed", "pool_disposed"]


async def test_successful_maintenance_updates_readiness_heartbeat() -> None:
    settings = settings_for_test()
    queue = Mock(recover=AsyncMock(), heartbeat=AsyncMock())
    worker = EmailWorker(settings, queue, MockEmailProvider())
    task = asyncio.create_task(worker.maintain_queue())
    try:
        async with asyncio.timeout(1):
            while not worker.is_ready():
                await asyncio.sleep(0.01)
        queue.heartbeat.assert_awaited_once_with(
            worker.worker_id, settings.email_worker_concurrency
        )
    finally:
        worker.stop()
        await asyncio.wait_for(task, 1)
    assert not worker.is_ready()


@pytest.mark.parametrize("exit_kind", ["error", "normal", "cancelled"])
async def test_unexpected_exit_fails_readiness_without_logging_secrets(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, exit_kind: str
) -> None:
    settings = settings_for_test()
    application, _ = fake_api(monkeypatch, settings)
    worker = EmailWorker(settings, Mock(), MockEmailProvider())
    go = asyncio.Event()

    async def run() -> None:
        worker.last_heartbeat = monotonic()
        await go.wait()
        if exit_kind == "error":
            raise RuntimeError("private-provider-payload")
        if exit_kind == "cancelled":
            raise asyncio.CancelledError

    monkeypatch.setattr(worker, "run", run)
    monkeypatch.setattr(embedded, "create_worker", Mock(return_value=worker))
    caplog.set_level(logging.INFO, logger="logsbee_email")
    async with application.router.lifespan_context(application):
        runtime = application.state.embedded_worker
        go.set()
        await asyncio.wait({runtime.task}, timeout=1)
        assert runtime.task.done()
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://test"
        ) as c:
            assert (await c.get("/health")).status_code == 200
            assert (await c.get("/ready")).status_code == 503
    assert "email_embedded_worker_failed" in caplog.text
    assert "private-provider-payload" not in caplog.text


async def test_shutdown_cancels_and_joins_stuck_work_before_closing_providers(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    settings = settings_for_test()
    worker = EmailWorker(settings, Mock(), MockEmailProvider())
    events: list[str] = []
    started = asyncio.Event()

    async def stuck() -> None:
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            events.append("cancelled")

    async def close() -> None:
        events.append("closed")

    monkeypatch.setattr(worker, "run", stuck)
    monkeypatch.setattr(worker.providers[0], "close", close)
    monkeypatch.setattr(embedded, "create_worker", Mock(return_value=worker))
    monkeypatch.setattr(embedded, "SHUTDOWN_GRACE_SECONDS", 0.01)
    caplog.set_level(logging.INFO, logger="logsbee_email")
    async with embedded.run_embedded_worker(settings, Mock()) as runtime:
        await asyncio.wait_for(started.wait(), 1)
    assert runtime.task.done() and runtime.task.cancelled()
    assert events == ["cancelled", "closed"]
    assert "email_embedded_worker_shutdown_timeout" in caplog.text


async def test_duplicate_worker_rejected_and_slot_reusable(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = settings_for_test()
    worker = EmailWorker(settings, Mock(), MockEmailProvider())
    other = EmailWorker(settings, Mock(), MockEmailProvider())

    async def run() -> None:
        await worker.stopping.wait()

    async def other_run() -> None:
        await other.stopping.wait()

    monkeypatch.setattr(worker, "run", run)
    monkeypatch.setattr(other, "run", other_run)
    factory = Mock(side_effect=[worker, other])
    monkeypatch.setattr(embedded, "create_worker", factory)
    async with embedded.run_embedded_worker(settings, Mock()):
        with pytest.raises(RuntimeError, match="already active"):
            async with embedded.run_embedded_worker(settings, Mock()):
                pytest.fail("second worker must not start")
        assert factory.call_count == 1
    async with embedded.run_embedded_worker(settings, Mock()):
        assert factory.call_count == 2


async def test_startup_failure_is_sanitized_and_releases_slot(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    settings = settings_for_test()
    worker = EmailWorker(settings, Mock(), MockEmailProvider())
    monkeypatch.setattr(worker, "run", AsyncMock())
    factory = Mock(side_effect=[ValueError("private-credential"), worker])
    monkeypatch.setattr(embedded, "create_worker", factory)
    transport = logging.getLogger("httpx")
    previous_level = transport.level
    with pytest.raises(RuntimeError, match="could not initialize") as error:
        async with embedded.run_embedded_worker(settings, Mock()):
            pytest.fail("failed worker must not start")
    assert "private-credential" not in str(error.value) + caplog.text
    assert "email_embedded_worker_initialization_failed" in caplog.text
    assert transport.level == previous_level
    async with embedded.run_embedded_worker(settings, Mock()):
        assert factory.call_count == 2
        assert transport.level > logging.CRITICAL
    assert transport.level == previous_level


async def test_close_attempts_all_providers_without_leaking_errors(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    primary, backup = MockEmailProvider(), MockEmailProvider()
    first_close = AsyncMock(side_effect=RuntimeError("private-transport"))
    backup_close = AsyncMock()
    monkeypatch.setattr(primary, "close", first_close)
    monkeypatch.setattr(backup, "close", backup_close)
    worker = EmailWorker(settings_for_test(), Mock(), primary, (backup,))
    await worker.close()
    first_close.assert_awaited_once()
    backup_close.assert_awaited_once()
    assert "email_worker_provider_close_failed" in caplog.text
    assert "private-transport" not in caplog.text


async def test_dedicated_worker_still_uses_shared_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = settings_for_test(False)
    worker = Mock(run=AsyncMock(), close=AsyncMock())
    factory = Mock(return_value=worker)
    dispose = AsyncMock()
    handler = Mock()
    monkeypatch.setattr(email_worker, "get_settings", lambda: settings)
    monkeypatch.setattr(email_worker, "create_worker", factory)
    monkeypatch.setattr(database_session, "engine", SimpleNamespace(dispose=dispose))
    with monkeypatch.context() as signal_patch:
        signal_patch.setattr(signal, "signal", handler)
        await email_worker.main()
    factory.assert_called_once_with(settings, database_session.session_factory)
    worker.run.assert_awaited_once()
    worker.close.assert_awaited_once()
    dispose.assert_awaited_once()
    assert handler.call_count == 2


async def test_dedicated_worker_rejects_embedded_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(email_worker, "get_settings", lambda: settings_for_test(True))
    factory = Mock()
    monkeypatch.setattr(email_worker, "create_worker", factory)
    with pytest.raises(RuntimeError, match="cannot run in embedded mode"):
        await email_worker.main()
    factory.assert_not_called()
