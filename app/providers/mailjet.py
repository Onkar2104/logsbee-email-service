"""Mailjet API email provider."""

import httpx

from app.providers.base import EmailContent, EmailDeliveryResult
from app.providers.http_provider import HttpEmailProvider


class MailjetProvider(HttpEmailProvider):
    """Deliver email through the Mailjet v3.1 API."""

    provider_name = "mailjet"
    endpoint = "https://api.mailjet.com/v3.1/send"

    def __init__(
        self,
        api_key: str,
        api_secret: str,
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
        self._api_secret = api_secret

    async def send_email(self, email_content: EmailContent) -> EmailDeliveryResult:
        message: dict[str, object] = {
            "From": {"Email": email_content.sender_email, "Name": email_content.sender_name},
            "To": [{"Email": recipient} for recipient in email_content.recipients],
            "Subject": email_content.subject,
            "TrackOpens": "disabled",
            "TrackClicks": "disabled",
        }
        if email_content.html_body is not None:
            message["HTMLPart"] = email_content.html_body
        if email_content.text_body is not None:
            message["TextPart"] = email_content.text_body
        if email_content.reply_to:
            message["ReplyTo"] = {"Email": email_content.reply_to}
        if attachment := email_content.attachment:
            message["Attachments"] = [
                {
                    "ContentType": "application/pdf",
                    "Filename": attachment.filename,
                    "Base64Content": attachment.content_base64,
                }
            ]
        if email_content.attempt_id is not None:
            message["CustomID"] = str(email_content.attempt_id)
        return await self.post_email(
            email_content,
            headers={},
            auth=(self._api_key, self._api_secret),
            payload={"Messages": [message]},
        )
