"""Health and readiness endpoints."""

import asyncio
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import text

from app.api.authentication import DatabaseSession
from app.core.errors import error_responses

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
async def get_readiness(database: DatabaseSession) -> HealthResponse:
    """Check that the API can reach its migrated database."""
    try:
        async with asyncio.timeout(2):
            table = await database.scalar(text("SELECT to_regclass('queued_emails')"))
    except TimeoutError:
        raise HTTPException(status_code=503, detail="Database readiness check timed out") from None
    if table is None:
        raise HTTPException(status_code=503, detail="Email database is not migrated")
    return HealthResponse(status="ok", service="logsbee-email-service")
