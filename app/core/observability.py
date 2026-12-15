"""Request correlation, process metrics, and structured timing logs."""

import json
import logging
from datetime import UTC, datetime
from time import perf_counter
from uuid import UUID, uuid4

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

REGISTRY = CollectorRegistry()
REQUESTS = Counter(
    "logsbee_email_http_requests",
    "HTTP requests handled by this API process",
    ["method", "route", "status"],
    registry=REGISTRY,
)
REQUEST_DURATION = Histogram(
    "logsbee_email_http_duration_seconds",
    "HTTP request duration",
    ["method", "route"],
    registry=REGISTRY,
)
STAGE_DURATION = Histogram(
    "logsbee_email_stage_duration_seconds",
    "Email API operation duration",
    ["stage"],
    registry=REGISTRY,
)
DATABASE_STATEMENT_DURATION = Histogram(
    "logsbee_email_database_statement_duration_seconds",
    "Database statement duration grouped by a bounded operation category",
    ["operation"],
    registry=REGISTRY,
)
DATABASE_POOL_CHECKOUTS = Counter(
    "logsbee_email_database_pool_checkouts",
    "Database connection pool checkouts",
    registry=REGISTRY,
)
DATABASE_POOL_CHECKINS = Counter(
    "logsbee_email_database_pool_checkins",
    "Database connection pool checkins",
    registry=REGISTRY,
)
DATABASE_POOL_TIMEOUTS = Counter(
    "logsbee_email_database_pool_timeouts",
    "Database connection pool checkout timeouts",
    registry=REGISTRY,
)
DATABASE_POOL_CHECKED_OUT_PEAK = Gauge(
    "logsbee_email_database_pool_checked_out_peak",
    "Highest local database pool checkout count since API process start",
    registry=REGISTRY,
)
DATABASE_POOL_OVERFLOW_PEAK = Gauge(
    "logsbee_email_database_pool_overflow_peak",
    "Highest local database pool overflow since API process start",
    registry=REGISTRY,
)
SERVICE_RATE_LIMIT_LEASES = Counter(
    "logsbee_email_service_rate_limit_leases",
    "PostgreSQL-backed request allowance leases acquired by this process",
    registry=REGISTRY,
)
SERVICE_RATE_LIMIT_LOCAL_PERMITS = Counter(
    "logsbee_email_service_rate_limit_local_permits",
    "Authenticated requests admitted using locally held allowance permits",
    registry=REGISTRY,
)
SERVICE_RATE_LIMIT_REJECTIONS = Counter(
    "logsbee_email_service_rate_limit_rejections",
    "Authenticated requests rejected by the shared per-service limit",
    registry=REGISTRY,
)
SERVICE_RATE_LIMIT_LEASE_SIZE = Histogram(
    "logsbee_email_service_rate_limit_lease_size",
    "Number of shared request allowances reserved at a time",
    registry=REGISTRY,
)
logger = logging.getLogger("logsbee_email")
logger.setLevel(logging.INFO)


def log_event(event: str, level: int = logging.INFO, /, **fields: str | int | float) -> None:
    if logger.isEnabledFor(level):
        logger.log(
            level,
            json.dumps(
                {
                    "timestamp": datetime.now(UTC).isoformat(),
                    "level": logging.getLevelName(level),
                    "event": event,
                    **fields,
                }
            ),
        )


class RequestObservability:
    def __init__(self, app: ASGIApp, *, log_timings: bool) -> None:
        self.app = app
        self.log_timings = log_timings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        supplied_id = Headers(scope=scope).get("x-request-id")
        try:
            request_id = str(UUID(supplied_id)) if supplied_id else str(uuid4())
        except ValueError:
            request_id = str(uuid4())
        started = perf_counter()
        status = 500

        async def send_with_request_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["x-request-id"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            route = getattr(scope.get("route"), "path", "unmatched")
            raw_method = scope["method"]
            method = raw_method if raw_method in {"GET", "POST", "HEAD", "OPTIONS"} else "OTHER"
            duration = perf_counter() - started
            REQUESTS.labels(method, route, str(status)).inc()
            REQUEST_DURATION.labels(method, route).observe(duration)
            if self.log_timings:
                log_event(
                    "http_request",
                    request_id=request_id,
                    method=method,
                    route=route,
                    status=status,
                    duration_seconds=round(duration, 6),
                )
