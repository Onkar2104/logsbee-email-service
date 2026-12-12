"""Health and readiness endpoints."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """Typed response returned by the liveness endpoint."""

    status: Literal["ok"]
    service: str


@router.get("/health", response_model=HealthResponse, summary="Check API liveness")
async def get_health() -> HealthResponse:
    """Report that the API process is running."""
    return HealthResponse(status="ok", service="logsbee-email-service")


@router.get("/ready", response_model=HealthResponse, summary="Check API readiness")
async def get_readiness() -> HealthResponse:
    """Report basic readiness; dependency checks are added with database initialization."""
    return HealthResponse(status="ok", service="logsbee-email-service")

