"""PostgreSQL-backed circuit breaker shared by all worker processes."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.observability import log_event
from app.models.provider_delivery import ProviderCircuit
from app.providers.base import EmailDeliveryResult, ProviderFailureKind


@dataclass(frozen=True)
class ProviderPermit:
    provider: str
    generation: int
    probe_id: UUID | None = None


class ProviderHealth:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        threshold: int,
        cooldown_seconds: float,
        probe_seconds: float,
    ) -> None:
        self.sessions = sessions
        self.threshold = threshold
        self.cooldown = timedelta(seconds=cooldown_seconds)
        self.probe_duration = timedelta(seconds=probe_seconds)

    @staticmethod
    async def lock_circuit(session: AsyncSession, provider: str) -> ProviderCircuit | None:
        return await session.scalar(
            select(ProviderCircuit).where(ProviderCircuit.provider == provider).with_for_update()
        )

    async def reserve(self, provider: str) -> ProviderPermit | None:
        async with self.sessions.begin() as session:
            now = datetime.now(UTC)
            await session.execute(
                insert(ProviderCircuit)
                .values(provider=provider, consecutive_failures=0, generation=0, updated_at=now)
                .on_conflict_do_nothing()
            )
            circuit = await self.lock_circuit(session, provider)
            assert circuit is not None
            now = datetime.now(UTC)
            if circuit.opened_until is None:
                return ProviderPermit(provider, circuit.generation)
            if circuit.opened_until > now or (circuit.probe_until and circuit.probe_until > now):
                return None
            circuit.generation += 1
            circuit.probe_id = uuid4()
            circuit.probe_until = now + self.probe_duration
            circuit.updated_at = now
            permit = ProviderPermit(provider, circuit.generation, circuit.probe_id)
        log_event(
            "email_provider_circuit_transition",
            provider=provider,
            previous_state="open",
            state="half_open",
            generation=permit.generation,
        )
        return permit

    async def record(
        self,
        permit: ProviderPermit,
        outcome: EmailDeliveryResult | ProviderFailureKind | None,
    ) -> None:
        next_state = None
        async with self.sessions.begin() as session:
            circuit = await self.lock_circuit(session, permit.provider)
            if circuit is None or circuit.generation != permit.generation:
                return
            now = datetime.now(UTC)
            if permit.probe_id is not None:
                if circuit.probe_id != permit.probe_id:
                    return
                circuit.probe_id = None
                circuit.probe_until = None
            if outcome is None or outcome is ProviderFailureKind.EXPIRED:
                return
            circuit.updated_at = now
            previous_state = "half_open" if permit.probe_id else "closed"
            if outcome in (ProviderFailureKind.RETRYABLE, ProviderFailureKind.AMBIGUOUS):
                circuit.consecutive_failures += 1
                if permit.probe_id or circuit.consecutive_failures >= self.threshold:
                    circuit.opened_until = now + self.cooldown
                    circuit.generation += 1
                    next_state = "open"
            else:
                circuit.consecutive_failures = 0
                circuit.opened_until = None
                if permit.probe_id:
                    next_state = "closed"
            generation = circuit.generation
        if next_state is not None:
            log_event(
                "email_provider_circuit_transition",
                logging.WARNING if next_state == "open" else logging.INFO,
                provider=permit.provider,
                previous_state=previous_state,
                state=next_state,
                generation=generation,
            )
