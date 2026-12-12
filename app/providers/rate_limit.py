"""Async request pacing for provider-specific rate limits."""

import asyncio


class ProviderRateLimiter:
    """Enforce a maximum average request rate per provider instance."""

    def __init__(self, requests_per_second: float) -> None:
        if requests_per_second <= 0:
            raise ValueError("Provider request rate must be greater than zero")
        self._minimum_interval_seconds = 1 / requests_per_second
        self._next_request_time = 0.0
        self._lock = asyncio.Lock()

    async def wait_for_permit(self) -> None:
        """Wait until the next provider request can begin."""
        loop = asyncio.get_running_loop()
        async with self._lock:
            delay_seconds = self._next_request_time - loop.time()
            if delay_seconds > 0:
                await asyncio.sleep(delay_seconds)
            self._next_request_time = loop.time() + self._minimum_interval_seconds

