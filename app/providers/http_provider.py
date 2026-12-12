"""Shared HTTP transport and error classification for email APIs."""

import httpx

from app.providers.base import (
    EmailContent,
    EmailDeliveryResult,
    EmailProvider,
    EmailProviderError,
    ProviderFailureKind,
)
from app.providers.rate_limit import ProviderRateLimiter


class HttpEmailProvider(EmailProvider):
    """Reusable HTTP client wrapper for JSON email APIs."""

    endpoint: str

    def __init__(
        self,
        *,
        timeout_seconds: float = 10.0,
        requests_per_second: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._rate_limiter = ProviderRateLimiter(requests_per_second)
        self._http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds), transport=transport
        )

    async def post_email(
        self,
        email_content: EmailContent,
        *,
        headers: dict[str, str],
        auth: tuple[str, str] | None = None,
        payload: dict[str, object],
    ) -> EmailDeliveryResult:
        """Send a provider JSON request and normalize response failures."""
        await self._rate_limiter.wait_for_permit()
        try:
            if auth is None:
                response = await self._http_client.post(
                    self.endpoint, headers=headers, json=payload
                )
            else:
                response = await self._http_client.post(
                    self.endpoint, headers=headers, auth=auth, json=payload
                )
        except httpx.TimeoutException as error:
            raise EmailProviderError(
                "Provider timed out after request submission; delivery is ambiguous",
                ProviderFailureKind.AMBIGUOUS,
            ) from error
        except httpx.TransportError as error:
            raise EmailProviderError(
                "Provider connection failed before a response was received",
                ProviderFailureKind.RETRYABLE,
            ) from error

        if response.is_error:
            failure_kind = (
                ProviderFailureKind.RETRYABLE
                if response.status_code in {408, 425, 429} or response.status_code >= 500
                else ProviderFailureKind.PERMANENT
            )
            raise EmailProviderError(
                f"{self.provider_name} returned HTTP {response.status_code}", failure_kind
            )
        response_payload = response.json()
        message_id = self.find_message_id(response_payload)
        return EmailDeliveryResult(
            provider_name=self.provider_name,
            provider_message_id=message_id if isinstance(message_id, str) else None,
        )

    async def close(self) -> None:
        await self._http_client.aclose()

    @classmethod
    def find_message_id(cls, response_payload: object) -> str | None:
        """Extract a provider message identifier from known response shapes."""
        if isinstance(response_payload, dict):
            for field_name in ("id", "messageId", "MessageID"):
                value = response_payload.get(field_name)
                if isinstance(value, str):
                    return value
            for value in response_payload.values():
                message_id = cls.find_message_id(value)
                if message_id is not None:
                    return message_id
        if isinstance(response_payload, list):
            for value in response_payload:
                message_id = cls.find_message_id(value)
                if message_id is not None:
                    return message_id
        return None

