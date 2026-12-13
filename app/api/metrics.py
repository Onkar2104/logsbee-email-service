"""Authenticated Prometheus metrics backed by the local process and PostgreSQL."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Response
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, generate_latest
from prometheus_client.core import GaugeMetricFamily
from sqlalchemy import extract, func, select
from sqlalchemy.pool import QueuePool

from app.api.authentication import DatabaseSession, require_service_permission
from app.core.errors import error_responses
from app.core.observability import REGISTRY
from app.core.settings import get_settings
from app.database.session import engine
from app.models import EmailAttempt, ProviderCircuit, QueuedEmail, WorkerHeartbeat
from app.models.email_queue import PENDING_EMAIL_STATUSES
from app.services.service_authentication import ServiceIdentity

router = APIRouter(tags=["monitoring"])
MetricsReader = Annotated[ServiceIdentity, Depends(require_service_permission("metrics:read"))]


class DatabaseMetrics:
    def __init__(self, metrics: list[GaugeMetricFamily]) -> None:
        self.metrics = metrics

    def collect(self) -> list[GaugeMetricFamily]:
        return self.metrics


@router.get(
    "/metrics",
    response_class=Response,
    responses={
        **error_responses(401, 403, 429, 503),
        200: {"description": "Prometheus metrics", "content": {"text/plain": {}}},
    },
)
async def get_metrics(identity: MetricsReader, database: DatabaseSession) -> Response:
    settings = get_settings()
    now = datetime.now(UTC)
    statuses = await database.execute(
        select(QueuedEmail.status, func.count()).group_by(QueuedEmail.status)
    )
    email_states = GaugeMetricFamily(
        "logsbee_email_rows", "Email rows by delivery state", labels=["state"]
    )
    for status, count in statuses:
        email_states.add_metric([status], count)
    oldest = await database.scalar(
        select(func.min(QueuedEmail.available_at)).where(
            QueuedEmail.status.in_(PENDING_EMAIL_STATUSES), QueuedEmail.available_at <= now
        )
    )
    since = now - timedelta(days=1)
    attempts = await database.execute(
        select(
            EmailAttempt.provider,
            EmailAttempt.outcome,
            func.count(),
            func.avg(extract("epoch", EmailAttempt.finished_at - EmailAttempt.started_at)),
        )
        .where(EmailAttempt.started_at >= since)
        .group_by(EmailAttempt.provider, EmailAttempt.outcome)
    )
    attempt_counts = GaugeMetricFamily(
        "logsbee_email_attempts_last_day",
        "Provider attempts over the past 24 hours",
        labels=["provider", "outcome"],
    )
    provider_duration = GaugeMetricFamily(
        "logsbee_email_attempt_duration_mean_seconds",
        "Mean attempt duration over the past 24 hours",
        labels=["provider", "outcome"],
    )
    for row in attempts:
        provider, outcome, attempt_count, duration = cast(
            tuple[str, str | None, int, Decimal | None], tuple(row)
        )
        labels = [provider, outcome or "processing"]
        attempt_counts.add_metric(labels, attempt_count)
        if duration is not None:
            provider_duration.add_metric(labels, float(duration))
    circuits = await database.scalars(select(ProviderCircuit))
    available = GaugeMetricFamily(
        "logsbee_email_provider_circuit_closed",
        "Whether the provider circuit is closed",
        labels=["provider"],
    )
    for circuit in circuits:
        available.add_metric([circuit.provider], int(circuit.opened_until is None))
    fresh = now - timedelta(seconds=max(30, settings.email_worker_heartbeat_seconds * 3))
    workers, concurrency = (
        await database.execute(
            select(func.count(), func.sum(WorkerHeartbeat.concurrency)).where(
                WorkerHeartbeat.last_seen_at >= fresh
            )
        )
    ).one()
    registry = CollectorRegistry()
    pool = cast(QueuePool, engine.sync_engine.pool)
    registry.register(
        DatabaseMetrics(
            [
                email_states,
                attempt_counts,
                provider_duration,
                available,
                GaugeMetricFamily(
                    "logsbee_email_database_up", "PostgreSQL read succeeded", value=1
                ),
                GaugeMetricFamily(
                    "logsbee_email_oldest_ready_seconds",
                    "Age of the oldest ready email",
                    value=(now - oldest).total_seconds() if oldest else 0,
                ),
                GaugeMetricFamily(
                    "logsbee_email_workers_active", "Workers with recent heartbeats", value=workers
                ),
                GaugeMetricFamily(
                    "logsbee_email_worker_concurrency",
                    "Concurrency of recently active workers",
                    value=concurrency or 0,
                ),
                GaugeMetricFamily(
                    "logsbee_email_database_pool_size",
                    "Configured base size of the local SQLAlchemy connection pool",
                    value=pool.size(),
                ),
                GaugeMetricFamily(
                    "logsbee_email_database_pool_checked_out",
                    "Connections currently checked out from the local pool",
                    value=pool.checkedout(),
                ),
                GaugeMetricFamily(
                    "logsbee_email_database_pool_checked_in",
                    "Idle connections currently available in the local pool",
                    value=pool.checkedin(),
                ),
                GaugeMetricFamily(
                    "logsbee_email_database_pool_overflow",
                    "Connections currently above the local pool base size",
                    value=max(0, pool.overflow()),
                ),
            ]
        )
    )
    return Response(
        generate_latest(REGISTRY) + generate_latest(registry), media_type=CONTENT_TYPE_LATEST
    )
