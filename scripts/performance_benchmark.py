"""Benchmark the authenticated API in a local Uvicorn process and isolated test schema."""

from __future__ import annotations

import argparse
import asyncio
import base64
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from math import ceil
from pathlib import Path
from statistics import median
from time import perf_counter
from uuid import UUID, uuid4

import jwt
import psycopg
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from httpx import AsyncClient, Limits
from sqlalchemy import create_engine, delete, text
from sqlalchemy.engine import URL, Engine
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from alembic import command
from app.core.event_loop import create_event_loop
from app.database.local_database import load_local_database_url
from app.models import ServiceClient, ServicePublicKey, ServiceRequestLimit

ROOT = Path(__file__).resolve().parents[1]
API_HOST = "127.0.0.1"
REQUEST_PERMISSIONS = ["email:send", "email:read", "metrics:read"]
SAMPLE_BODY = {
    "recipient": "performance@example.com",
    "template_name": "welcome",
}


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, ceil(fraction * len(ordered)) - 1)]


def migrate_isolated_schema(engine: Engine, schema: str) -> None:
    with engine.begin() as connection:
        database_name = connection.scalar(text("SELECT current_database()"))
        if database_name != "logsbee_email_test":
            raise RuntimeError("Benchmark refused an unexpected database")
        connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
        config = Config(str(ROOT / "alembic.ini"))
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def create_test_identity(engine: Engine, schema: str) -> tuple[UUID, str]:
    client_id = uuid4()
    key_id = f"performance-{uuid4().hex}"
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key().public_bytes(
        Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
    )
    issuer = f"performance-{uuid4().hex}"
    audience = f"performance-{uuid4().hex}"
    with Session(engine) as session:
        session.execute(text(f'SET search_path TO "{schema}"'))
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
            ServicePublicKey(
                key_id=key_id,
                public_key_pem=public_key.decode(),
                is_active=True,
            )
        )
        session.add(client)
        session.commit()
    token_key = private_key
    token_data = f"{key_id}|{issuer}|{audience}|{client_id}"
    _PRIVATE_KEYS[token_data] = token_key
    return client_id, token_data


_PRIVATE_KEYS: dict[str, rsa.RSAPrivateKey] = {}


def create_token(token_data: str) -> str:
    key_id, issuer, audience, _ = token_data.split("|")
    private_key = _PRIVATE_KEYS[token_data]
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "iss": issuer,
            "aud": audience,
            "sub": "performance-benchmark",
            "product": "logsbee",
            "permissions": REQUEST_PERMISSIONS,
            "iat": now,
            "exp": now + timedelta(minutes=4),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": key_id},
    )


class PostgreSQLWaitSampler:
    """Collect aggregate PostgreSQL wait counts without retaining query text."""

    def __init__(self, url: URL) -> None:
        self.url = url
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.samples = 0
        self.lock_wait_samples = 0
        self.rate_limit_lock_samples = 0
        self.maximum_active = 0
        self.errors: Counter[str] = Counter()

    def start(self) -> None:
        self.thread = threading.Thread(target=self._sample, name="postgres-wait-sampler")
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        if self.thread is not None:
            self.thread.join(timeout=5)

    def _sample(self) -> None:
        query = """
            SELECT
                count(*) FILTER (WHERE wait_event_type = 'Lock'),
                count(*) FILTER (
                    WHERE wait_event_type = 'Lock'
                      AND query ILIKE '%service_request_limits%'
                ),
                count(*) FILTER (WHERE query ILIKE '%service_request_limits%'),
                count(*) FILTER (WHERE state = 'active')
            FROM pg_stat_activity
            WHERE datname = current_database()
              AND pid <> pg_backend_pid()
              AND backend_type = 'client backend'
        """
        dsn = self.url.set(drivername="postgresql").render_as_string(hide_password=False)
        try:
            with psycopg.connect(dsn, autocommit=True) as connection:
                while not self.stop_event.is_set():
                    sample = connection.execute(query).fetchone()
                    if sample is None:
                        raise RuntimeError("PostgreSQL wait sampler returned no aggregate row")
                    lock_waiters, limiter_lock_waiters, _, active = sample
                    self.samples += 1
                    self.lock_wait_samples += int(lock_waiters > 0)
                    self.rate_limit_lock_samples += int(limiter_lock_waiters > 0)
                    self.maximum_active = max(self.maximum_active, active)
                    self.stop_event.wait(0.02)
        except Exception as error:
            # Report sampler capability without retaining server errors or query text.
            self.errors[type(error).__name__] += 1


async def wait_until_ready(base_url: str, process: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + 30
    async with AsyncClient(timeout=1) as client:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"Uvicorn exited with status {process.returncode}")
            try:
                response = await client.get(f"{base_url}/ready")
                if response.status_code == 200:
                    return
            except Exception:
                pass
            await asyncio.sleep(0.1)
    raise TimeoutError("Uvicorn readiness timed out")


async def request_batch(
    client: AsyncClient,
    *,
    method: str,
    requests: Sequence[tuple[str, Mapping[str, object] | None]],
) -> tuple[list[float], list[str], list[str], float]:
    statuses: list[str] = []
    latencies: list[float] = []
    response_ids: list[str] = []
    batch_started = perf_counter()

    async def send_one(
        path: str, body: Mapping[str, object] | None
    ) -> tuple[float, str, str | None]:
        started = perf_counter()
        if method == "POST":
            response = await client.post(path, json=body)
        else:
            response = await client.get(path)
        elapsed_ms = (perf_counter() - started) * 1000
        email_id = None
        if response.status_code in {200, 202}:
            data = response.json().get("data")
            if isinstance(data, dict) and isinstance(data.get("email_id"), str):
                email_id = data["email_id"]
        return elapsed_ms, str(response.status_code), email_id

    outcomes = await asyncio.gather(
        *(send_one(path, body) for path, body in requests), return_exceptions=True
    )
    for outcome in outcomes:
        if isinstance(outcome, BaseException):
            statuses.append(type(outcome).__name__)
        else:
            elapsed_ms, status, email_id = outcome
            latencies.append(elapsed_ms)
            statuses.append(status)
            if email_id is not None:
                response_ids.append(email_id)
    return latencies, statuses, response_ids, perf_counter() - batch_started


async def run_case(
    *,
    port: int,
    concurrency: int,
    token_data: str,
    schema: str,
    wait_sampler: PostgreSQLWaitSampler,
    bulk_size: int,
) -> dict[str, object]:
    token = create_token(token_data)
    base_url = f"http://{API_HOST}:{port}"
    environment = os.environ.copy()
    environment.update(
        {
            "APP_ENVIRONMENT": "test",
            "EMAIL_ENCRYPTION_KEY": base64.b64encode(secrets.token_bytes(32)).decode(),
            "PGOPTIONS": f"-c search_path={schema}",
            "PERFORMANCE_TIMING_ENABLED": "false",
        }
    )
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "main:app",
            "--host",
            API_HOST,
            "--port",
            str(port),
            "--loop",
            "app.core.event_loop:create_event_loop",
            "--no-access-log",
        ],
        cwd=ROOT,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    try:
        await wait_until_ready(base_url, process)
        limits = Limits(
            max_connections=concurrency,
            max_keepalive_connections=concurrency,
        )
        headers = {"Authorization": f"Bearer {token}"}
        async with AsyncClient(
            base_url=base_url, headers=headers, limits=limits, timeout=30
        ) as client:
            warmup_response = await client.post(
                "/api/v1/emails/send",
                json={**SAMPLE_BODY, "idempotency_key": f"warmup-{uuid4().hex}"},
            )
            if warmup_response.status_code != 202:
                raise RuntimeError(f"Warmup submission returned {warmup_response.status_code}")

            send_requests = [
                (
                    "/api/v1/emails/send",
                    {**SAMPLE_BODY, "idempotency_key": f"load-{uuid4().hex}"},
                )
                for _ in range(concurrency)
            ]
            wait_sampler.start()
            submit_latencies, submit_statuses, email_ids, submit_seconds = await request_batch(
                client, method="POST", requests=send_requests
            )
            status_requests = [
                (f"/api/v1/emails/{email_id}", None) for email_id in email_ids
            ]
            status_latencies, status_codes, _, status_seconds = await request_batch(
                client, method="GET", requests=status_requests
            )
            bulk_requests = [
                (
                    "/api/v1/emails/bulk",
                    {
                        "emails": [
                            {
                                **SAMPLE_BODY,
                                "idempotency_key": f"bulk-{uuid4().hex}",
                            }
                            for _ in range(bulk_size)
                        ]
                    },
                )
                for _ in range(concurrency)
            ]
            bulk_latencies, bulk_statuses, _, bulk_seconds = await request_batch(
                client, method="POST", requests=bulk_requests
            )
            wait_sampler.stop()

            metrics_response = await client.get("/metrics")
            pool_metrics: dict[str, float] = {}
            stage_metrics: dict[str, dict[str, float]] = {}
            statement_metrics: dict[str, dict[str, float]] = {}
            if metrics_response.status_code == 200:
                for line in metrics_response.text.splitlines():
                    parts = line.split()
                    if len(parts) != 2:
                        continue
                    name, raw_value = parts
                    if name.startswith("logsbee_email_database_pool_") and not name.endswith(
                        "_created"
                    ):
                        value = float(raw_value)
                        pool_metrics[name] = float(value)
                    stage_match = re.fullmatch(
                        r'logsbee_email_stage_duration_seconds_(sum|count)'
                        r'\{stage="([a-z_]+)"\}',
                        name,
                    )
                    if stage_match:
                        measurement, label = stage_match.groups()
                        stage_metrics.setdefault(label, {})[measurement] = float(raw_value)
                    statement_match = re.fullmatch(
                        r'logsbee_email_database_statement_duration_seconds_(sum|count)'
                        r'\{operation="([a-z_]+)"\}',
                        name,
                    )
                    if statement_match:
                        measurement, label = statement_match.groups()
                        statement_metrics.setdefault(label, {})[measurement] = float(raw_value)
            return {
                "concurrency": concurrency,
                "submission_p50_ms": median(submit_latencies),
                "submission_p95_ms": percentile(submit_latencies, 0.95),
                "submission_p99_ms": percentile(submit_latencies, 0.99),
                "submission_throughput_per_second": concurrency / submit_seconds,
                "submission_statuses": dict(Counter(submit_statuses)),
                "submitted_email_ids": len(email_ids),
                "status_p50_ms": median(status_latencies) if status_latencies else None,
                "status_p95_ms": percentile(status_latencies, 0.95) if status_latencies else None,
                "status_p99_ms": percentile(status_latencies, 0.99) if status_latencies else None,
                "status_throughput_per_second": (
                    concurrency / status_seconds if status_seconds else None
                ),
                "status_codes": dict(Counter(status_codes)),
                "bulk_size": bulk_size,
                "bulk_p50_ms": median(bulk_latencies),
                "bulk_p95_ms": percentile(bulk_latencies, 0.95),
                "bulk_requests_per_second": concurrency / bulk_seconds,
                "bulk_email_count": concurrency * bulk_size,
                "bulk_statuses": dict(Counter(bulk_statuses)),
                "pool_metrics": pool_metrics,
                "stage_metrics": stage_metrics,
                "statement_metrics": statement_metrics,
                "wait_samples": wait_sampler.samples,
                "lock_wait_samples": wait_sampler.lock_wait_samples,
                "rate_limit_lock_samples": wait_sampler.rate_limit_lock_samples,
                "maximum_active_sessions": wait_sampler.maximum_active,
                "wait_sampler_errors": dict(wait_sampler.errors),
            }
    finally:
        wait_sampler.stop()
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


async def run_benchmarks(
    *,
    engine: Engine,
    schema: str,
    url: URL,
    port: int,
    repeats: int,
    concurrency_values: list[int],
    bulk_size: int,
) -> None:
    client_id, token_data = create_test_identity(engine, schema)
    for concurrency in concurrency_values:
        for repeat in range(1, repeats + 1):
            with engine.begin() as connection:
                if connection.scalar(text("SELECT current_database()")) != "logsbee_email_test":
                    raise RuntimeError("Benchmark refused an unexpected database")
                connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
                connection.execute(
                    delete(ServiceRequestLimit).where(
                        ServiceRequestLimit.service_client_id == client_id
                    )
                )
            result = await run_case(
                port=port,
                concurrency=concurrency,
                token_data=token_data,
                schema=schema,
                wait_sampler=PostgreSQLWaitSampler(url),
                bulk_size=bulk_size,
            )
            result["repeat"] = repeat
            print(f"RESULT {result}", flush=True)
            port += 1
    del _PRIVATE_KEYS[token_data]


def run() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18090)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--concurrency", default="10,50,100")
    parser.add_argument("--bulk-size", type=int, default=10)
    arguments = parser.parse_args()
    if arguments.repeat < 1:
        parser.error("--repeat must be at least one")
    if arguments.bulk_size < 1 or arguments.bulk_size > 100:
        parser.error("--bulk-size must be between 1 and 100")
    try:
        concurrency_values = [int(value) for value in arguments.concurrency.split(",")]
    except ValueError:
        parser.error("--concurrency must be a comma-separated list of integers")
    if not concurrency_values or any(value < 1 or value > 100 for value in concurrency_values):
        parser.error("concurrency values must be between 1 and 100")
    with socket.socket() as probe:
        try:
            probe.bind((API_HOST, arguments.port))
        except OSError:
            parser.error(f"port {arguments.port} is unavailable")

    url = load_local_database_url("test")
    assert url is not None
    engine = create_engine(url, connect_args={"connect_timeout": 5}, hide_parameters=True)
    schema = f"perf_v1_{uuid4().hex}"
    try:
        with engine.begin() as connection:
            if connection.scalar(text("SELECT current_database()")) != "logsbee_email_test":
                raise RuntimeError("Benchmark refused an unexpected database")
            connection.execute(CreateSchema(schema))
        migrate_isolated_schema(engine, schema)
        asyncio.run(
            run_benchmarks(
                engine=engine,
                schema=schema,
                url=url,
                port=arguments.port,
                repeats=arguments.repeat,
                concurrency_values=concurrency_values,
                bulk_size=arguments.bulk_size,
            ),
            loop_factory=create_event_loop,
        )
    finally:
        with engine.begin() as connection:
            if connection.scalar(text("SELECT current_database()")) != "logsbee_email_test":
                raise RuntimeError("Benchmark refused to clean up an unexpected database")
            connection.execute(DropSchema(schema, cascade=True))
        engine.dispose()


if __name__ == "__main__":
    run()
