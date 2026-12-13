"""Install timing probes only in the isolated benchmark Uvicorn process."""

from __future__ import annotations

import argparse
import asyncio
from collections import defaultdict
from collections.abc import Callable
from os import environ
from time import perf_counter
from typing import ParamSpec, TypeVar, cast
from unittest.mock import patch

import uvicorn
from fastapi import FastAPI
from sqlalchemy import event, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import ConnectionPoolEntry, PoolProxiedConnection, QueuePool

from app.core.observability import REGISTRY
from scripts.performance_benchmark import summarize_ms

Parameters = ParamSpec("Parameters")
ReturnValue = TypeVar("ReturnValue")


def operation_metrics() -> dict[tuple[str, str, str], float]:
    measurements: dict[tuple[str, str, str], float] = {}
    for family in REGISTRY.collect():
        for sample in family.samples:
            name = sample.name
            if name.startswith("logsbee_email_stage_duration_seconds"):
                group, label = "stage", sample.labels["stage"]
            elif name.startswith("logsbee_email_database_statement_duration_seconds"):
                group, label = "statement", sample.labels["operation"]
            elif name == "logsbee_email_http_requests_total" and sample.labels["route"].startswith(
                "/api/v1/emails/"
            ):
                group, label = "http", sample.labels["status"]
            else:
                continue
            suffix = name.rsplit("_", 1)[1]
            if suffix in {"count", "sum", "total"}:
                key = (group, label, suffix)
                measurements[key] = measurements.get(key, 0.0) + sample.value
            elif suffix == "bucket" and sample.labels["le"] == "0.05":
                measurements[group, label, "at_most_50ms"] = sample.value
    return measurements


class DatabaseTimings:
    def __init__(self, engine: Engine) -> None:
        self.active = False
        self.measurements: defaultdict[str, list[float]] = defaultdict(list)
        self.checkout_starts: dict[int, float] = {}
        self.transaction_starts: dict[int, float] = {}
        self.pool = cast(QueuePool, engine.pool)
        self.peak_checked_out = 0
        self.loop_sample: asyncio.TimerHandle | None = None
        self.previous_metrics: dict[tuple[str, str, str], float] = {}

        # SQLAlchemy pool events fire after acquisition. Wrap the actual queue wait
        # here, in the benchmark process only, so connection setup and pre-ping are separate.
        pool_queue = self.pool._pool
        get_connection = pool_queue.get

        def get_from_queue(block: bool = True, timeout: float | None = None) -> ConnectionPoolEntry:
            started = perf_counter()
            waiting = block and pool_queue.empty()
            try:
                return get_connection(block, timeout)
            finally:
                if waiting:
                    self.record("pool_queue_wait", started)

        pool_queue.get = get_from_queue  # type: ignore[method-assign]
        self.pool.connect = self.timed("pool_acquire", self.pool.connect)  # type: ignore[method-assign]
        engine.dialect.connect = self.timed(  # type: ignore[method-assign]
            "new_connection", engine.dialect.connect
        )
        for operation in ("commit", "rollback"):
            method = f"do_{operation}"
            original = getattr(engine.dialect, method)
            setattr(engine.dialect, method, self.finish_transaction(operation, original))

        event.listen(self.pool, "checkout", self.checkout)
        event.listen(self.pool, "checkin", self.checkin)
        event.listen(engine, "begin", self.begin)

    def record(self, name: str, started: float) -> None:
        if self.active:
            self.measurements[name].append((perf_counter() - started) * 1000)

    def timed(
        self, name: str, call: Callable[Parameters, ReturnValue]
    ) -> Callable[Parameters, ReturnValue]:
        def measure(*args: Parameters.args, **kwargs: Parameters.kwargs) -> ReturnValue:
            started = perf_counter()
            try:
                return call(*args, **kwargs)
            finally:
                self.record(name, started)

        return measure

    def checkout(
        self, connection: DBAPIConnection, entry: ConnectionPoolEntry, proxy: object
    ) -> None:
        if self.active:
            self.checkout_starts[id(entry)] = perf_counter()
            self.peak_checked_out = max(self.peak_checked_out, self.pool.checkedout())

    def checkin(self, connection: DBAPIConnection | None, entry: ConnectionPoolEntry) -> None:
        started = self.checkout_starts.pop(id(entry), None)
        if started is not None:
            self.record("connection_hold", started)

    def begin(self, connection: Connection) -> None:
        if self.active:
            self.transaction_starts[id(connection.connection)] = perf_counter()

    def finish_transaction(
        self, operation: str, call: Callable[[PoolProxiedConnection], None]
    ) -> Callable[[PoolProxiedConnection], None]:
        def measure(connection: PoolProxiedConnection) -> None:
            transaction_start = self.transaction_starts.pop(id(connection), None)
            started = perf_counter()
            try:
                call(connection)
            finally:
                if transaction_start is not None:
                    self.record(operation, started)
                    self.record("transaction_lifetime", transaction_start)

        return measure

    def start(self) -> None:
        self.previous_metrics = operation_metrics()
        self.active = True
        loop = asyncio.get_running_loop()
        interval = 0.02

        def sample_loop_lag(deadline: float) -> None:
            now = loop.time()
            self.measurements["event_loop_lag"].append(max(0, now - deadline) * 1000)
            self.loop_sample = loop.call_at(now + interval, sample_loop_lag, now + interval)

        deadline = loop.time() + interval
        self.loop_sample = loop.call_at(deadline, sample_loop_lag, deadline)

    def report(self) -> dict[str, object]:
        self.active = False
        if self.loop_sample is not None:
            self.loop_sample.cancel()
        metrics: defaultdict[str, dict[str, dict[str, float]]] = defaultdict(dict)
        for key, value in operation_metrics().items():
            group, label, suffix = key
            metrics[group].setdefault(label, {})[suffix] = value - self.previous_metrics.get(key, 0)
        return {
            "pool": {
                "size": self.pool.size(),
                "max_overflow": self.pool._max_overflow,
                "peak_checked_out": self.peak_checked_out,
                "unfinished_checkouts": len(self.checkout_starts),
                "unfinished_transactions": len(self.transaction_starts),
            },
            "timings": {name: summarize_ms(values) for name, values in self.measurements.items()},
            **metrics,
        }


def create_benchmark_app(pool_size: int | None = None, max_overflow: int | None = None) -> FastAPI:
    if environ.get("APP_ENVIRONMENT") != "test" or not environ.get("PGAPPNAME", "").startswith(
        "perf_v1_"
    ):
        raise RuntimeError("Benchmark probes require an isolated test process")

    def create_benchmark_engine(url: str, **options: object) -> AsyncEngine:
        if pool_size is not None:
            options.update(pool_size=pool_size, max_overflow=max_overflow)
        return create_async_engine(url, **options)

    with patch("sqlalchemy.ext.asyncio.create_async_engine", create_benchmark_engine):
        from app.database.session import engine
    from app.main import app

    timings = DatabaseTimings(engine.sync_engine)

    @app.post("/benchmark/start", include_in_schema=False)
    async def start_measurement() -> None:
        async with engine.connect() as connection:
            schema = await connection.scalar(text("SELECT current_schema()"))
            database = await connection.scalar(text("SELECT current_database()"))
        if database != "logsbee_email_test" or f"-c search_path={schema}" != environ.get(
            "PGOPTIONS"
        ):
            raise RuntimeError("Benchmark process refused an unexpected PostgreSQL schema")
        timings.start()

    @app.get("/benchmark/measurements", include_in_schema=False)
    async def collect_measurements() -> dict[str, object]:
        return timings.report()

    return app


def run() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--pool-size", type=int)
    parser.add_argument("--max-overflow", type=int)
    args = parser.parse_args()
    uvicorn.run(
        create_benchmark_app(args.pool_size, args.max_overflow),
        host="127.0.0.1",
        port=args.port,
        loop="app.core.event_loop:create_event_loop",
        access_log=False,
    )


if __name__ == "__main__":
    run()
