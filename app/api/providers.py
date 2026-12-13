"""Service-scoped delivery usage and provider health."""

from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select

from app.api.authentication import DatabaseSession, require_service_permission
from app.core.errors import ApiSuccess, ResponseCode, error_responses
from app.core.settings import get_settings
from app.models import EmailAttempt, ProviderCircuit, QueuedEmail
from app.providers.factory import configured_provider_names
from app.services.service_authentication import ServiceIdentity

router = APIRouter(prefix="/api/v1/providers", tags=["providers"])
ProviderReader = Annotated[ServiceIdentity, Depends(require_service_permission("provider:read"))]


class CircuitState(StrEnum):
    UNKNOWN = "unknown"
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class ProviderStatus(BaseModel):
    provider: str
    circuit: CircuitState
    consecutive_failures: int
    retry_at: datetime | None
    last_updated_at: datetime | None


class ProviderUsage(BaseModel):
    provider: str
    outcome: str
    attempts: int


@router.get("/status", responses=error_responses(401, 403, 429, 503))
async def get_provider_status(
    identity: ProviderReader,
    database: DatabaseSession,
) -> ApiSuccess[list[ProviderStatus]]:
    providers = configured_provider_names(get_settings())
    circuits = await database.scalars(
        select(ProviderCircuit).where(ProviderCircuit.provider.in_(providers))
    )
    by_provider = {circuit.provider: circuit for circuit in circuits}
    results = []
    now = datetime.now(UTC)
    for name in providers:
        circuit = by_provider.get(name)
        if circuit is None:
            results.append(
                ProviderStatus(
                    provider=name,
                    circuit=CircuitState.UNKNOWN,
                    consecutive_failures=0,
                    retry_at=None,
                    last_updated_at=None,
                )
            )
            continue
        if circuit.opened_until is None:
            state = CircuitState.CLOSED
        elif circuit.opened_until > now:
            state = CircuitState.OPEN
        else:
            state = CircuitState.HALF_OPEN
        results.append(
            ProviderStatus(
                provider=name,
                circuit=state,
                consecutive_failures=circuit.consecutive_failures,
                retry_at=circuit.opened_until,
                last_updated_at=circuit.updated_at,
            )
        )
    return ApiSuccess(
        code=ResponseCode.PROVIDER_STATUS, message="Provider status retrieved.", data=results
    )


@router.get("/usage", responses=error_responses(401, 403, 422, 429, 503))
async def get_provider_usage(
    identity: ProviderReader,
    database: DatabaseSession,
    days: Annotated[int, Query(ge=1, le=90)] = 7,
) -> ApiSuccess[list[ProviderUsage]]:
    rows = await database.execute(
        select(EmailAttempt.provider, EmailAttempt.outcome, func.count())
        .join(QueuedEmail, QueuedEmail.id == EmailAttempt.email_id)
        .where(
            QueuedEmail.product == identity.product,
            QueuedEmail.service_client_id == identity.client_id,
            EmailAttempt.started_at >= datetime.now(UTC) - timedelta(days=days),
        )
        .group_by(EmailAttempt.provider, EmailAttempt.outcome)
        .order_by(EmailAttempt.provider, EmailAttempt.outcome)
    )
    return ApiSuccess(
        code=ResponseCode.PROVIDER_USAGE,
        message="Provider usage retrieved.",
        data=[
            ProviderUsage(provider=name, outcome=outcome or "processing", attempts=count)
            for name, outcome, count in rows
        ],
    )
