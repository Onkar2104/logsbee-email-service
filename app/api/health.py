"""Health and readiness endpoints."""

import asyncio
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import text

from app.api.authentication import DatabaseSession
from app.core.errors import error_responses
from app.workers.embedded import EmbeddedWorker

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """Typed response returned by the liveness endpoint."""

    status: Literal["ok"]
    service: str


@router.get("/health", response_model=HealthResponse, summary="Check API liveness")
async def get_health() -> HealthResponse:
    """Report that the API process is running."""
    return HealthResponse(status="ok", service="logsbee-email-service")


@router.get(
    "/ready",
    response_model=HealthResponse,
    summary="Check API readiness",
    responses=error_responses(503),
)
async def get_readiness(request: Request, database: DatabaseSession) -> HealthResponse:
    """Check the migrated database and, when enabled, this process's worker."""
    try:
        async with asyncio.timeout(2):
            table = await database.scalar(text("SELECT to_regclass('queued_emails')"))
    except TimeoutError:
        raise HTTPException(status_code=503, detail="Database readiness check timed out") from None
    if table is None:
        raise HTTPException(status_code=503, detail="Email database is not migrated")
    if request.app.state.settings.email_embedded_worker_enabled:
        runtime: EmbeddedWorker | None = request.app.state.embedded_worker
        if runtime is None or not runtime.is_ready():
            raise HTTPException(status_code=503, detail="Embedded email worker is not ready")
    return HealthResponse(status="ok", service="logsbee-email-service")
