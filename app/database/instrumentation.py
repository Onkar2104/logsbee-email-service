"""Low-cardinality SQL and connection-pool instrumentation."""

from time import perf_counter

from sqlalchemy import event
from sqlalchemy.engine import Connection, ExecutionContext
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import ConnectionPoolEntry

from app.core.observability import (
    DATABASE_POOL_CHECKINS,
    DATABASE_POOL_CHECKOUTS,
    DATABASE_STATEMENT_DURATION,
)

_STATEMENT_STARTED_KEY = "logsbee_email_statement_started_at"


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
        DATABASE_POOL_CHECKOUTS.inc()

    @event.listens_for(sync_engine.pool, "checkin")
    def record_checkin(
        dbapi_connection: object | None,
        connection_record: ConnectionPoolEntry,
    ) -> None:
        DATABASE_POOL_CHECKINS.inc()
