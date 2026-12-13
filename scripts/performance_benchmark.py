"""Measure authenticated HTTP workloads against loopback Uvicorn and PostgreSQL."""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import platform
import secrets
import socket
import subprocess
import sys
import threading
from collections import Counter
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from math import ceil, isfinite
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid4

import jwt
import psycopg
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from httpx import AsyncClient, HTTPError, Limits, RequestError
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from alembic import command
from app.core.event_loop import create_event_loop
from app.core.settings import Settings
from app.database.local_database import load_local_database_url
from app.models import QueuedEmail, ServiceClient, ServicePublicKey
from app.models.email_queue import EmailPriority, EmailStatus

ROOT = Path(__file__).resolve().parents[1]
API_HOST = "127.0.0.1"
REQUEST_PERMISSIONS = ["email:send", "email:read"]
SAMPLE_BODY = {"recipient": "performance@example.com", "template_name": "welcome"}
WAIT_SAMPLE_SECONDS = 0.02


def summarize_ms(values: list[float]) -> dict[str, float | int]:
    if not values:
        return {"count": 0}
    ordered = sorted(values)
    return {
        "count": len(values),
        "mean_ms": sum(values) / len(values),
        "p50_ms": ordered[ceil(0.50 * len(values)) - 1],
        "p95_ms": ordered[ceil(0.95 * len(values)) - 1],
        "p99_ms": ordered[ceil(0.99 * len(values)) - 1],
        "max_ms": ordered[-1],
    }


@contextmanager
def isolated_schema(engine: Engine) -> Iterator[str]:
    schema = f"perf_v1_{uuid4().hex}"
    with engine.begin() as connection:
        if connection.scalar(text("SELECT current_database()")) != "logsbee_email_test":
            raise RuntimeError("Benchmark refused an unexpected database")
        connection.execute(CreateSchema(schema))
    try:
        with engine.begin() as connection:
            connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            config = Config(str(ROOT / "alembic.ini"))
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        yield schema
    finally:
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))


def create_test_identity(
    engine: Engine, schema: str, status_rows: int, token_lifetime: int
) -> tuple[str, list[UUID]]:
    client_id = uuid4()
    key_id = f"performance-{uuid4().hex}"
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key().public_bytes(
        Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
    )
    issuer = f"performance-{uuid4().hex}"
    audience = f"performance-{uuid4().hex}"
    email_ids = [uuid4() for _ in range(status_rows)]
    now = datetime.now(UTC)
    with Session(engine) as session, session.begin():
        session.execute(text(f'SET LOCAL search_path TO "{schema}"'))
        client = ServiceClient(
            id=client_id,
            service_name=issuer,
            token_issuer=issuer,
            token_audience=audience,
            authorized_products=["logsbee"],
            authorized_permissions=REQUEST_PERMISSIONS,
            is_active=True,
        )
        client.public_keys.append(
            ServicePublicKey(key_id=key_id, public_key_pem=public_key.decode(), is_active=True)
        )
        session.add(client)
        session.flush()
        # Seed terminal synthetic rows so cold GETs require no earlier authenticated HTTP request.
        session.add_all(
            QueuedEmail(
                id=email_id,
                service_client_id=client_id,
                product="logsbee",
                idempotency_key=f"status-{email_id.hex}",
                request_digest=bytes(32),
                status=EmailStatus.ACCEPTED,
                priority=EmailPriority.NORMAL,
                attempt_count=1,
                available_at=now,
            )
            for email_id in email_ids
        )
    token = jwt.encode(
        {
            "iss": issuer,
            "aud": audience,
            "sub": "performance-benchmark",
            "product": "logsbee",
            "permissions": REQUEST_PERMISSIONS,
            "iat": now,
            "exp": now + timedelta(seconds=min(token_lifetime, 300)),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": key_id},
    )
    return token, email_ids


class PostgreSQLWaitSampler:
    """Sample only the case's PostgreSQL backends at a bounded frequency."""

    def __init__(self, url: URL, application_name: str) -> None:
        self.url = url
        self.application_name = application_name
        self.stop_event = threading.Event()
        self.ready_event = threading.Event()
        self.thread = threading.Thread(target=self._sample, name="postgres-wait-sampler")
        self.samples = 0
        self.peak_active = 0
        self.peak_sessions = 0
        self.peak_idle_in_transaction = 0
        self.wait_observations: Counter[str] = Counter()
        self.errors: Counter[str] = Counter()

    def _sample(self) -> None:
        query = """
            SELECT state, wait_event_type, wait_event,
                   wait_event_type = 'Lock' AND strpos(query, 'service_request_limits') > 0
            FROM pg_stat_activity
            WHERE datname = current_database() AND application_name = %s
        """
        dsn = self.url.set(drivername="postgresql").render_as_string(hide_password=False)
        try:
            with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as connection:
                self.ready_event.set()
                while not self.stop_event.is_set():
                    rows = connection.execute(query, (self.application_name,)).fetchall()
                    self.samples += 1
                    self.peak_sessions = max(self.peak_sessions, len(rows))
                    self.peak_active = max(
                        self.peak_active, sum(row[0] == "active" for row in rows)
                    )
                    self.peak_idle_in_transaction = max(
                        self.peak_idle_in_transaction,
                        sum(row[0] == "idle in transaction" for row in rows),
                    )
                    for state, wait_type, wait_event, limiter_lock in rows:
                        if wait_type and state != "idle":
                            self.wait_observations[f"{wait_type}:{wait_event}"] += 1
                        if limiter_lock:
                            self.wait_observations["rate_limit_lock"] += 1
                    self.stop_event.wait(WAIT_SAMPLE_SECONDS)
        except (psycopg.Error, OSError) as error:
            self.errors[type(error).__name__] += 1
        finally:
            self.ready_event.set()

    @contextmanager
    def measure(self) -> Iterator[None]:
        self.thread.start()
        try:
            self.ready_event.wait(timeout=5)
            yield
        finally:
            self.stop_event.set()
            self.thread.join()

    def report(self) -> dict[str, object]:
        return {
            "samples": self.samples,
            "peak_active": self.peak_active,
            "peak_sessions": self.peak_sessions,
            "peak_idle_in_transaction": self.peak_idle_in_transaction,
            "backend_wait_observations": dict(self.wait_observations),
            "errors": dict(self.errors),
        }


@dataclass(frozen=True)
class BenchmarkCase:
    operation: str
    workload: str
    temperature: str
    concurrency: int
    requests: int
    arrival_rate: float
    bulk_size: int
    keepalive: bool


def build_request(
    case: BenchmarkCase, email_id: UUID | None = None
) -> tuple[str, str, Mapping[str, object] | None]:
    if case.operation == "status":
        return "GET", f"/api/v1/emails/{email_id}", None
    if case.operation == "bulk":
        emails = [
            {**SAMPLE_BODY, "idempotency_key": f"bulk-{uuid4().hex}"} for _ in range(case.bulk_size)
        ]
        return "POST", "/api/v1/emails/bulk", {"emails": emails}
    return (
        "POST",
        "/api/v1/emails/send",
        {**SAMPLE_BODY, "idempotency_key": f"load-{uuid4().hex}"},
    )


async def wait_until_ready(base_url: str, process: subprocess.Popen[bytes]) -> None:
    deadline = perf_counter() + 30
    async with AsyncClient(timeout=1, trust_env=False) as client:
        while perf_counter() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"Uvicorn exited with status {process.returncode}")
            try:
                response = await client.get(f"{base_url}/ready")
                if response.status_code == 200:
                    return
            except RequestError:
                pass
            await asyncio.sleep(0.1)
    raise TimeoutError("Uvicorn readiness timed out")


async def measure_requests(
    client: AsyncClient,
    case: BenchmarkCase,
    email_ids: list[UUID],
) -> dict[str, object]:
    expected_status = 200 if case.operation == "status" else 202
    concurrency = asyncio.Semaphore(case.concurrency)
    latencies: list[float] = []
    outcomes: Counter[str] = Counter()
    transport_failures: Counter[str] = Counter()
    requests = [
        build_request(case, email_ids[index] if email_ids else None)
        for index in range(case.requests)
    ]
    batch_started = perf_counter()

    async def send_one(
        index: int, method: str, path: str, body: Mapping[str, object] | None
    ) -> None:
        scheduled = batch_started
        if case.workload == "sustained":
            scheduled += index / case.arrival_rate
            await asyncio.sleep(max(0, scheduled - perf_counter()))
        transport_event = "before_transport"
        opened_connection = False

        async def trace(event_name: str, info: dict[str, object]) -> None:
            nonlocal transport_event, opened_connection
            transport_event = event_name
            if event_name == "connection.connect_tcp.started":
                opened_connection = True

        async with concurrency:
            try:
                response = await client.request(
                    method, path, json=body, extensions={"trace": trace}
                )
            except RequestError as error:
                error_name = type(error).__name__
                outcomes[error_name] += 1
                connection = "new_tcp" if opened_connection else "no_new_tcp"
                transport_failures[f"{error_name}:{transport_event}:{connection}"] += 1
                return
            outcomes[str(response.status_code)] += 1
            if response.status_code == expected_status:
                latencies.append((perf_counter() - scheduled) * 1000)

    await asyncio.gather(*(send_one(index, *request) for index, request in enumerate(requests)))
    elapsed = perf_counter() - batch_started
    return {
        "outcomes": dict(outcomes),
        "transport_failures": dict(transport_failures),
        "successful_latency": summarize_ms(latencies),
        "successful_requests_per_second": len(latencies) / elapsed,
        "elapsed_seconds": elapsed,
        "valid": len(latencies) == len(requests),
    }


async def run_case(
    *,
    case: BenchmarkCase,
    engine: Engine,
    url: URL,
    schema: str,
    port: int,
    token_lifetime: int,
    pool_options: tuple[int, int] | None,
) -> dict[str, object]:
    warmups = int(case.temperature == "warm")
    token, email_ids = create_test_identity(
        engine, schema, case.requests + warmups if case.operation == "status" else 0, token_lifetime
    )
    base_url = f"http://{API_HOST}:{port}"
    application_name = f"{schema}_{port}"
    environment = {
        **os.environ,
        "APP_ENVIRONMENT": "test",
        "TEST_DATABASE_URL": url.render_as_string(hide_password=False),
        "EMAIL_ENCRYPTION_KEY": base64.b64encode(secrets.token_bytes(32)).decode(),
        "EMAIL_ENCRYPTION_ROTATION_KEYS": "",
        "EMAIL_INDEX_KEY": "",
        "PGOPTIONS": f"-c search_path={schema}",
        "PGAPPNAME": application_name,
        "PERFORMANCE_TIMING_ENABLED": "false",
    }
    command_line = [sys.executable, "-m", "scripts.benchmark_database", "--port", str(port)]
    if pool_options is not None:
        pool_size, overflow = pool_options
        command_line.extend(("--pool-size", str(pool_size), "--max-overflow", str(overflow)))
    process = subprocess.Popen(
        command_line,
        cwd=ROOT,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    sampler = PostgreSQLWaitSampler(url, application_name)
    try:
        await wait_until_ready(base_url, process)
        limits = Limits(
            max_connections=case.concurrency,
            max_keepalive_connections=case.concurrency if case.keepalive else 0,
        )
        async with (
            AsyncClient(
                base_url=base_url,
                headers={"Authorization": f"Bearer {token}"},
                limits=limits,
                timeout=30,
                trust_env=False,
            ) as client,
            AsyncClient(base_url=base_url, timeout=5, trust_env=False) as control,
        ):
            if warmups:
                method, path, body = build_request(case, email_ids.pop() if email_ids else None)
                response = await client.request(method, path, json=body)
                expected_status = 200 if case.operation == "status" else 202
                if response.status_code != expected_status:
                    return {"valid": False, "warmup_status": response.status_code}
            with sampler.measure():
                (await control.post("/benchmark/start")).raise_for_status()
                result = await measure_requests(client, case, email_ids)
                telemetry = (await control.get("/benchmark/measurements")).raise_for_status().json()
            result.update(database=telemetry, postgres=sampler.report())
            return result
    except HTTPError as error:
        return {"valid": False, "control_or_warmup_error": type(error).__name__}
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


async def run_benchmarks(
    engine: Engine,
    url: URL,
    schema: str,
    port: int,
    cases: list[BenchmarkCase],
    repeats: int,
    token_lifetime: int,
    pool_options: tuple[int, int] | None,
) -> bool:
    all_valid = True
    for repeat in range(1, repeats + 1):
        for case in cases:
            result = await run_case(
                case=case,
                engine=engine,
                url=url,
                schema=schema,
                port=port,
                token_lifetime=token_lifetime,
                pool_options=pool_options,
            )
            print(
                "RESULT " + json.dumps({"repeat": repeat, **vars(case), **result}),
                flush=True,
            )
            all_valid = all_valid and result["valid"] is True
            port += 1
    return all_valid


def run() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18090)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--concurrency", default="10,50,100")
    parser.add_argument("--bulk-size", type=int, default=10)
    parser.add_argument("--operations", default="send,status,bulk")
    parser.add_argument("--workloads", default="single,burst")
    parser.add_argument("--temperatures", default="warm,cold")
    parser.add_argument("--sustained-requests", type=int, default=120)
    parser.add_argument("--arrival-rate", type=float, default=25)
    parser.add_argument("--no-keepalive", action="store_true")
    parser.add_argument("--pool-size", type=int)
    parser.add_argument("--max-overflow", type=int)
    arguments = parser.parse_args()
    if arguments.repeat < 1:
        parser.error("--repeat must be at least one")
    if not 1 <= arguments.bulk_size <= 100:
        parser.error("--bulk-size must be between 1 and 100")
    if arguments.sustained_requests < 1:
        parser.error("--sustained-requests must be at least one")
    if not isfinite(arguments.arrival_rate) or arguments.arrival_rate <= 0:
        parser.error("--arrival-rate must be positive and finite")
    pool_options = None
    if arguments.pool_size is not None or arguments.max_overflow is not None:
        size, overflow = arguments.pool_size, arguments.max_overflow
        if size is None or overflow is None or size < 1 or overflow < 0 or size + overflow > 30:
            parser.error(
                "supply both pool options with a positive size and total capacity up to 30"
            )
        pool_options = (size, overflow)
    try:
        concurrency_values = [int(value) for value in arguments.concurrency.split(",")]
    except ValueError:
        parser.error("--concurrency must be a comma-separated list of integers")
    if any(not 1 <= value <= 100 for value in concurrency_values):
        parser.error("concurrency values must be between 1 and 100")
    operations = arguments.operations.split(",")
    workloads = arguments.workloads.split(",")
    temperatures = arguments.temperatures.split(",")
    if set(operations) - {"send", "status", "bulk"}:
        parser.error("--operations accepts send,status,bulk")
    if set(workloads) - {"single", "burst", "sustained"}:
        parser.error("--workloads accepts single,burst,sustained")
    if set(temperatures) - {"warm", "cold"}:
        parser.error("--temperatures accepts warm,cold")
    # Test mode reads environment variables and ignores dotenv files for regular settings.
    settings = Settings(_env_file=None, app_environment="test")
    cases = [
        BenchmarkCase(
            operation,
            workload,
            temperature,
            concurrency,
            arguments.sustained_requests if workload == "sustained" else concurrency,
            arguments.arrival_rate if workload == "sustained" else 0,
            arguments.bulk_size if operation == "bulk" else 1,
            not arguments.no_keepalive,
        )
        for workload in workloads
        for temperature in temperatures
        for concurrency in ([1] if workload == "single" else concurrency_values)
        for operation in operations
    ]
    if any(
        case.requests + int(case.temperature == "warm") > settings.service_request_limit_per_minute
        for case in cases
    ):
        parser.error("measured requests plus warmup must fit the configured per-service minute cap")
    if any(
        case.arrival_rate
        and (case.requests - 1) / case.arrival_rate + 35
        >= min(settings.service_token_default_lifetime_seconds, 300)
        for case in cases
    ):
        parser.error("sustained workload must finish within its service token lifetime")
    if not 1 <= arguments.port <= 65536 - len(cases) * arguments.repeat:
        parser.error("the case port range must fit between 1 and 65535")
    with socket.socket() as probe:
        try:
            probe.bind((API_HOST, arguments.port))
        except OSError:
            parser.error(f"port {arguments.port} is unavailable")

    url = load_local_database_url("test")
    assert url is not None
    engine = create_engine(url, connect_args={"connect_timeout": 5}, hide_parameters=True)
    try:
        with isolated_schema(engine) as schema:
            with engine.connect() as connection:
                postgres = {
                    name: value
                    for name, value in connection.execute(
                        text("""
                        SELECT name, setting || COALESCE(unit, '')
                        FROM pg_settings
                        WHERE name IN (
                            'server_version', 'max_connections', 'shared_buffers',
                            'synchronous_commit', 'fsync', 'track_io_timing'
                        )
                    """)
                    )
                }
            print(
                "ENVIRONMENT "
                + json.dumps(
                    {
                        "platform": platform.platform(),
                        "logical_cpus": os.cpu_count(),
                        "python": platform.python_version(),
                        "libraries": {
                            package: version(package)
                            for package in ("uvicorn", "sqlalchemy", "psycopg", "httpx")
                        },
                        "postgres": postgres,
                        "per_service_minute_cap": settings.service_request_limit_per_minute,
                        "wait_poll_interval_seconds": WAIT_SAMPLE_SECONDS,
                    }
                ),
                flush=True,
            )
            valid = asyncio.run(
                run_benchmarks(
                    engine,
                    url,
                    schema,
                    arguments.port,
                    cases,
                    arguments.repeat,
                    settings.service_token_default_lifetime_seconds,
                    pool_options,
                ),
                loop_factory=create_event_loop,
            )
    finally:
        engine.dispose()
    if not valid:
        raise SystemExit(1)


if __name__ == "__main__":
    run()
