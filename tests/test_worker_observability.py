"""Check terminal logging and payload-free worker diagnostics."""

import asyncio
import json
import logging
import os
import subprocess
import sys
from unittest.mock import Mock

import pytest

from app.core.settings import Settings
from app.providers.mock import MockEmailProvider
from app.workers.email_worker import EmailWorker


@pytest.mark.parametrize(
    ("level", "expected_events"),
    [("debug", ["debug_probe", "warning_probe"]), ("WARNING", ["warning_probe"])],
)
def test_worker_terminal_respects_configured_log_level(
    level: str, expected_events: list[str]
) -> None:
    script = """
import logging
from app.core.observability import log_event
from app.workers import email_worker

async def observe():
    log_event("debug_probe", logging.DEBUG)
    logging.getLogger("httpcore.connection").debug("private-transport-message")
    log_event("warning_probe", logging.WARNING)

email_worker.main = observe
email_worker.run_worker()
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
        env={**os.environ, "APP_ENVIRONMENT": "test", "LOG_LEVEL": level},
    )
    assert "private-transport-message" not in result.stderr
    records = [json.loads(line) for line in result.stderr.splitlines()]
    assert [record["event"] for record in records] == expected_events
    assert records[-1]["level"] == "WARNING"


async def test_worker_logs_start_graceful_stop_and_coalesced_database_failure(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="logsbee_email")
    worker = EmailWorker(
        Settings(_env_file=None, email_worker_concurrency=1), Mock(), MockEmailProvider()
    )
    started = asyncio.Event()

    async def wait_for_stop(**kwargs: object) -> None:
        started.set()
        await worker.stopping.wait()

    monkeypatch.setattr(worker, "listen", wait_for_stop)
    monkeypatch.setattr(worker, "maintain_queue", wait_for_stop)
    monkeypatch.setattr(worker, "deliver", wait_for_stop)
    task = asyncio.create_task(worker.run())
    await asyncio.wait_for(started.wait(), 1)
    worker.report_database_failure("maintain")
    worker.report_database_failure("maintain")
    worker.stop()
    await asyncio.wait_for(task, 1)
    records = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == "logsbee_email"
    ]
    assert [record["event"] for record in records] == [
        "email_worker_started",
        "email_worker_database_error",
        "email_worker_shutdown_requested",
        "email_worker_stopped",
    ]
    assert all(record["worker_id"] == str(worker.worker_id) for record in records)
    assert records[0]["concurrency"] == 1 and records[0]["providers"] == "mock"
    assert records[1]["failure_code"] == "queue_database_error"
