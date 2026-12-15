"""Resend transactional email provider."""

import httpx

from app.providers.base import EmailContent, EmailDeliveryResult
from app.providers.http_provider import HttpEmailProvider


class ResendProvider(HttpEmailProvider):
    """Deliver email through the Resend API."""

    provider_name = "resend"
    error_code_field = "name"
    endpoint = "https://api.resend.com/emails"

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
        sender = f"{email_content.sender_name} <{email_content.sender_email}>"
        payload: dict[str, object] = {
            "from": sender,
            "to": list(email_content.recipients),
            "subject": email_content.subject,
            "html": email_content.html_body,
            "text": email_content.text_body,
        }
        if email_content.reply_to:
            payload["reply_to"] = email_content.reply_to
        if attachment := email_content.attachment:
            payload["attachments"] = [
                {"filename": attachment.filename, "content": attachment.content_base64}
            ]
        headers = {"Authorization": f"Bearer {self._api_key}"}
        if email_content.attempt_id is not None:
            payload["tags"] = [{"name": "logsbee_attempt", "value": str(email_content.attempt_id)}]
            headers["Idempotency-Key"] = str(email_content.attempt_id)
        return await self.post_email(
            email_content,
            headers=headers,
            payload=payload,
        )
