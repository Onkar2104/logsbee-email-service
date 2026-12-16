"""ASGI-owned email worker lifecycle with no independent signal handlers."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from threading import Lock

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.observability import log_event
from app.core.settings import Settings
from app.workers.email_worker import EmailWorker, create_worker, worker_transport_log_guard

# Render's normal shutdown grace period is limited. Stop claiming immediately,
# give in-flight deliveries time to finish, then cancel and rely on lease recovery.
SHUTDOWN_GRACE_SECONDS = 20.0
_embedded_slot = Lock()


class EmbeddedWorker:
    """Own one running worker task and its provider resources, but not the API's pool."""

    def __init__(self, worker: EmailWorker) -> None:
        self.worker = worker
        self.task = asyncio.create_task(self._run(), name="embedded-email-worker")

    def is_ready(self) -> bool:
        return not self.task.done() and self.worker.is_ready()

    async def _run(self) -> None:
        try:
            await self.worker.run()
        except asyncio.CancelledError:
            if not self.worker.stopping.is_set():
                self._report_failure()
            raise
        except Exception:
            # Never attach provider/driver exceptions or payloads to this log.
            self._report_failure()
        else:
            if not self.worker.stopping.is_set():
                self._report_failure()

    def _report_failure(self) -> None:
        log_event(
            "email_embedded_worker_failed",
            logging.ERROR,
            worker_id=str(self.worker.worker_id),
            detail="The embedded worker stopped unexpectedly.",
        )

    async def shutdown(self) -> None:
        self.worker.stop()
        try:
            _, pending = await asyncio.wait({self.task}, timeout=SHUTDOWN_GRACE_SECONDS)
            if pending:
                log_event(
                    "email_embedded_worker_shutdown_timeout",
                    logging.WARNING,
                    worker_id=str(self.worker.worker_id),
                    detail="Stopping in-flight tasks; the queue will recover abandoned claims.",
                )
        finally:
            if not self.task.done():
                self.task.cancel()
            try:
                # Join cancelled tasks before closing provider clients. A cancelled delivery
                # leaves its durable lease for the existing ambiguity-safe recovery logic.
                await asyncio.gather(self.task, return_exceptions=True)
            finally:
                await self.worker.close()


@asynccontextmanager
async def run_embedded_worker(
    settings: Settings, sessions: async_sessionmaker[AsyncSession]
) -> AsyncIterator[EmbeddedWorker]:
    """Prevent a second embedded worker in this process, even across app factories."""
    if not _embedded_slot.acquire(blocking=False):
        raise RuntimeError("An embedded email worker is already active in this process")
    try:
        with worker_transport_log_guard():
            try:
                worker = create_worker(settings, sessions)
            except Exception:
                log_event(
                    "email_embedded_worker_initialization_failed",
                    logging.ERROR,
                    detail="The embedded worker could not initialize. Check its configuration.",
                )
                raise RuntimeError("Embedded email worker could not initialize") from None
            runtime = EmbeddedWorker(worker)
            try:
                yield runtime
            finally:
                await runtime.shutdown()
    finally:
        _embedded_slot.release()
