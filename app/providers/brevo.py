"""Brevo transactional email provider."""

import httpx

from app.providers.base import EmailContent, EmailDeliveryResult
from app.providers.http_provider import HttpEmailProvider


class BrevoProvider(HttpEmailProvider):
    """Deliver email through the Brevo transactional email API."""

    provider_name = "brevo"
    error_code_field = "code"
    endpoint = "https://api.brevo.com/v3/smtp/email"

    def __init__(
        self,
        api_key: str,
        *,
        timeout_seconds: float = 10.0,
        requests_per_second: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(
            timeout_seconds=timeout_seconds,
            requests_per_second=requests_per_second,
            transport=transport,
        )
        self._api_key = api_key

    async def send_email(self, email_content: EmailContent) -> EmailDeliveryResult:
        payload: dict[str, object] = {
            "sender": {"email": email_content.sender_email, "name": email_content.sender_name},
            "to": [{"email": recipient} for recipient in email_content.recipients],
            "subject": email_content.subject,
            "htmlContent": email_content.html_body,
            "textContent": email_content.text_body,
        }
        if email_content.reply_to:
            payload["replyTo"] = {"email": email_content.reply_to}
        if attachment := email_content.attachment:
            payload["attachment"] = [
                {"name": attachment.filename, "content": attachment.content_base64}
            ]
        if email_content.attempt_id is not None:
            payload["tags"] = [f"logsbee-{email_content.attempt_id}"]
        return await self.post_email(
            email_content,
            headers={"api-key": self._api_key, "accept": "application/json"},
            payload=payload,
        )
