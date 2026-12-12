"""Low-cardinality SQL and connection-pool instrumentation."""

from threading import Lock
from time import perf_counter
from typing import cast

from sqlalchemy import event
from sqlalchemy.engine import Connection, ExecutionContext
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import ConnectionPoolEntry, QueuePool

from app.core.observability import (
    DATABASE_POOL_CHECKED_OUT_PEAK,
    DATABASE_POOL_CHECKINS,
    DATABASE_POOL_CHECKOUTS,
    DATABASE_POOL_OVERFLOW_PEAK,
    DATABASE_STATEMENT_DURATION,
)

_POOL_PEAK_LOCK = Lock()
_POOL_CHECKED_OUT_PEAK = 0
_POOL_OVERFLOW_PEAK = 0


def classify_statement(statement: str) -> str:
    """Map SQL text to a fixed label without recording SQL or bound values."""
    normalized = statement.lower()
    if "service_request_limits" in normalized:
        return "service_rate_limit"
    if "service_public_keys" in normalized or "service_clients" in normalized:
        return "service_authentication"
    if "queued_emails" in normalized:
        return "email_queue"
    if "email_attempts" in normalized:
        return "email_attempts"
    if "provider_circuits" in normalized:
        return "provider_circuits"
    if "provider_events" in normalized:
        return "provider_events"
    if "suppressed_recipients" in normalized:
        return "recipient_suppression"
    if "worker_heartbeats" in normalized:
        return "worker_heartbeat"
    return "other"


def instrument_database_engine(engine: AsyncEngine) -> None:
    """Install payload-free SQL duration and pool checkout counters once per engine."""
    sync_engine = engine.sync_engine
    pool = cast(QueuePool, sync_engine.pool)

    @event.listens_for(sync_engine, "before_cursor_execute")
    def start_statement(
        connection: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: ExecutionContext,
        executemany: bool,
    ) -> None:
        context._logsbee_email_started_at = perf_counter()  # type: ignore[attr-defined]

    @event.listens_for(sync_engine, "after_cursor_execute")
    def finish_statement(
        connection: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: ExecutionContext,
        executemany: bool,
    ) -> None:
        started = getattr(context, "_logsbee_email_started_at", None)
        if isinstance(started, float):
            DATABASE_STATEMENT_DURATION.labels(classify_statement(statement)).observe(
                perf_counter() - started
            )

    @event.listens_for(sync_engine.pool, "checkout")
    def record_checkout(
        dbapi_connection: object,
        connection_record: ConnectionPoolEntry,
        connection_proxy: object,
    ) -> None:
        global _POOL_CHECKED_OUT_PEAK, _POOL_OVERFLOW_PEAK
        DATABASE_POOL_CHECKOUTS.inc()
        with _POOL_PEAK_LOCK:
            _POOL_CHECKED_OUT_PEAK = max(_POOL_CHECKED_OUT_PEAK, pool.checkedout())
            _POOL_OVERFLOW_PEAK = max(_POOL_OVERFLOW_PEAK, max(0, pool.overflow()))
            DATABASE_POOL_CHECKED_OUT_PEAK.set(_POOL_CHECKED_OUT_PEAK)
            DATABASE_POOL_OVERFLOW_PEAK.set(_POOL_OVERFLOW_PEAK)

    @event.listens_for(sync_engine.pool, "checkin")
    def record_checkin(
        dbapi_connection: object | None,
        connection_record: ConnectionPoolEntry,
    ) -> None:
        DATABASE_POOL_CHECKINS.inc()
