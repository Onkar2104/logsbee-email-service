"""In-memory provider for tests and local development."""

from app.providers.base import EmailContent, EmailDeliveryResult, EmailProvider


class MockEmailProvider(EmailProvider):
    """Collect email payloads without network access or real delivery."""

    provider_name = "mock"

    def __init__(self) -> None:
        self.sent_emails: list[EmailContent] = []

    async def send_email(self, email_content: EmailContent) -> EmailDeliveryResult:
        email_content.ensure_delivery_window()
        self.sent_emails.append(email_content)
        return EmailDeliveryResult(
            provider_name=self.provider_name,
            provider_message_id=f"mock-{len(self.sent_emails)}",
        )

