"""Strict shared per-service rate limiting with short process-local leases."""

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.observability import (
    SERVICE_RATE_LIMIT_LEASE_SIZE,
    SERVICE_RATE_LIMIT_LEASES,
    SERVICE_RATE_LIMIT_LOCAL_PERMITS,
    SERVICE_RATE_LIMIT_REJECTIONS,
    STAGE_DURATION,
)
from app.models.service_client import ServiceRequestLimit

MAX_LOCAL_LEASE_SIZE = 16


@dataclass
class RequestAllowanceState:
    """One event-loop-local allowance lease for a service and UTC minute."""

    minute: datetime
    remaining: int = 0
    waiting_requests: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class ServiceRateLimiter:
    """Reserve strict shared request capacity and amortize hot-row updates locally."""

    def __init__(self) -> None:
        self._states: dict[UUID, RequestAllowanceState] = {}
        self._last_cleanup_minute: datetime | None = None
        self.lease_acquisitions = 0

    async def consume(
        self,
        database_session: AsyncSession,
        service_client_id: UUID,
        *,
        maximum_requests: int,
        now: datetime | None = None,
    ) -> None:
        """Admit one request, enforcing the maximum across all API processes."""
        request_time = now or datetime.now(UTC)
        minute = request_time.astimezone(UTC).replace(second=0, microsecond=0)
        state = self._get_state(service_client_id, minute)
        state.waiting_requests += 1
        try:
            with STAGE_DURATION.labels("service_rate_limit_admission").time():
                async with state.lock:
                    if state.remaining == 0:
                        await self._acquire_lease(
                            database_session,
                            service_client_id,
                            minute,
                            state,
                            maximum_requests,
                            request_time,
                        )
                    state.remaining -= 1
                    SERVICE_RATE_LIMIT_LOCAL_PERMITS.inc()
        finally:
            state.waiting_requests -= 1

    def _get_state(self, service_client_id: UUID, minute: datetime) -> RequestAllowanceState:
        if self._last_cleanup_minute != minute:
            self._states = {
                client_id: state
                for client_id, state in self._states.items()
                if state.minute == minute
            }
            self._last_cleanup_minute = minute
        state = self._states.get(service_client_id)
        if state is None or state.minute != minute:
            state = RequestAllowanceState(minute)
            self._states[service_client_id] = state
        return state

    async def _acquire_lease(
        self,
        database_session: AsyncSession,
        service_client_id: UUID,
        minute: datetime,
        state: RequestAllowanceState,
        maximum_requests: int,
        request_time: datetime,
    ) -> None:
        lease_size = min(
            maximum_requests,
            MAX_LOCAL_LEASE_SIZE,
            max(1, state.waiting_requests),
        )
        with STAGE_DURATION.labels("service_rate_limit_update").time():
            granted = await self._reserve(
                database_session,
                service_client_id,
                minute,
                lease_size,
                maximum_requests,
            )
            if granted == 0 and lease_size > 1:
                granted = await self._reserve(
                    database_session, service_client_id, minute, 1, maximum_requests
                )

        if granted == 0:
            with STAGE_DURATION.labels("service_rate_limit_rollback").time():
                await database_session.rollback()
            SERVICE_RATE_LIMIT_REJECTIONS.inc()
            raise HTTPException(
                status_code=429,
                detail="Service request rate limit reached",
                headers={"Retry-After": str(60 - request_time.second)},
            )

        # Make the reservation durable before any locally cached permits are usable.
        with STAGE_DURATION.labels("service_rate_limit_commit").time():
            await database_session.commit()
        state.remaining = granted
        SERVICE_RATE_LIMIT_LEASES.inc()
        SERVICE_RATE_LIMIT_LEASE_SIZE.observe(granted)
        self.lease_acquisitions += 1

    @staticmethod
    async def _reserve(
        database_session: AsyncSession,
        service_client_id: UUID,
        minute: datetime,
        lease_size: int,
        maximum_requests: int,
    ) -> int:
        counter = ServiceRequestLimit
        statement = (
            insert(counter)
            .values(
                service_client_id=service_client_id,
                minute=minute,
                request_count=lease_size,
            )
            .on_conflict_do_update(
                index_elements=[counter.service_client_id, counter.minute],
                set_={"request_count": counter.request_count + lease_size},
                where=counter.request_count <= maximum_requests - lease_size,
            )
            .returning(counter.request_count)
        )
        result = await database_session.scalar(statement)
        return lease_size if result is not None else 0


service_rate_limiter = ServiceRateLimiter()
