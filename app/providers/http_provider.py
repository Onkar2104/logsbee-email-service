"""Shared HTTP transport and error classification for email APIs."""

import httpx

from app.core.delivery_failures import EmailFailureCode, safe_provider_code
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
    error_code_field = "code"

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
        email_content.ensure_delivery_window()
        try:
            if auth is None:
                response = await self._http_client.post(
                    self.endpoint, headers=headers, json=payload
                )
            else:
                response = await self._http_client.post(
                    self.endpoint, headers=headers, auth=auth, json=payload
                )
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as error:
            raise EmailProviderError(
                "Provider could not be reached",
                ProviderFailureKind.RETRYABLE,
                code=transport_failure_code(error),
            ) from error
        except httpx.TransportError as error:
            raise EmailProviderError(
                "Provider response was interrupted; delivery is ambiguous",
                ProviderFailureKind.AMBIGUOUS,
                code=transport_failure_code(error),
            ) from error

        if not response.is_success:
            status = response.status_code
            if status in {425, 429}:
                failure_kind = ProviderFailureKind.RETRYABLE
            elif status == 408 or status >= 500:
                failure_kind = ProviderFailureKind.AMBIGUOUS
            else:
                failure_kind = ProviderFailureKind.PERMANENT
            code = {
                401: EmailFailureCode.PROVIDER_AUTHENTICATION_FAILED,
                403: EmailFailureCode.PROVIDER_AUTHENTICATION_FAILED,
                408: EmailFailureCode.PROVIDER_TIMEOUT,
                429: EmailFailureCode.PROVIDER_RATE_LIMITED,
            }.get(status, EmailFailureCode.PROVIDER_HTTP_ERROR)
            provider_code = None
            if len(response.content) <= 16_384:
                try:
                    provider_code = self.find_error_code(response.json())
                except (ValueError, RecursionError):
                    pass
            raise EmailProviderError(
                f"{self.provider_name} returned HTTP {status}",
                failure_kind,
                code=code,
                http_status=status,
                provider_code=provider_code,
            )
        try:
            response_payload = response.json()
        except ValueError:
            raise EmailProviderError(
                "Provider acceptance response could not be read",
                ProviderFailureKind.AMBIGUOUS,
                code=EmailFailureCode.PROVIDER_RESPONSE_INVALID,
                http_status=response.status_code,
            ) from None
        message_id = self.find_message_id(response_payload)
        if not message_id:
            raise EmailProviderError(
                "Provider acceptance did not include a message identifier",
                ProviderFailureKind.AMBIGUOUS,
                code=EmailFailureCode.PROVIDER_RESPONSE_INVALID,
                http_status=response.status_code,
                provider_code=self.find_error_code(response_payload),
            )
        return EmailDeliveryResult(
            provider_name=self.provider_name,
            provider_message_id=message_id,
        )

    async def close(self) -> None:
        await self._http_client.aclose()

    def find_error_code(self, payload: object) -> str | None:
        if isinstance(payload, dict):
            return safe_provider_code(payload.get(self.error_code_field))
        return None

    @classmethod
    def find_message_id(cls, response_payload: object) -> str | None:
        """Extract a provider message identifier from known response shapes."""
        if isinstance(response_payload, dict):
            for field_name in ("id", "messageId", "MessageID"):
                value = response_payload.get(field_name)
                if isinstance(value, (str, int)) and not isinstance(value, bool):
                    return str(value)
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


def transport_failure_code(error: httpx.TransportError) -> EmailFailureCode:
    if isinstance(error, httpx.TimeoutException):
        return EmailFailureCode.PROVIDER_TIMEOUT
    return EmailFailureCode.PROVIDER_NETWORK_ERROR
