"""Offline tests for provider interfaces and HTTP response handling."""

import httpx
import pytest

from app.providers.base import EmailContent, EmailProviderError, ProviderFailureKind
from app.providers.brevo import BrevoProvider
from app.providers.factory import create_email_provider
from app.providers.mailjet import MailjetProvider
from app.providers.mock import MockEmailProvider
from app.providers.resend import ResendProvider
from app.providers.smtp import SmtpProvider


@pytest.fixture
def email_content() -> EmailContent:
    return EmailContent(
        recipients=("person@example.test",),
        subject="Welcome",
        sender_email="no-reply@example.test",
        sender_name="LogsBee",
        html_body="<p>Hello</p>",
        text_body="Hello",
    )


@pytest.mark.asyncio
async def test_mock_provider_records_emails(email_content: EmailContent) -> None:
    provider = MockEmailProvider()

    result = await provider.send_email(email_content)

    assert provider.sent_emails == [email_content]
    assert result.provider_message_id == "mock-1"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider_kind", "response_body", "expected_message_id"),
    [
        ("mailjet", {"Messages": [{"To": [{"MessageID": "mailjet-123"}]}]}, "mailjet-123"),
        ("brevo", {"messageId": "brevo-123"}, "brevo-123"),
        ("resend", {"id": "resend-123"}, "resend-123"),
    ],
)
async def test_http_providers_parse_acceptance_response(
    provider_kind: str,
    response_body: dict[str, object],
    expected_message_id: str,
    email_content: EmailContent,
) -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json=response_body)
    )
    if provider_kind == "mailjet":
        provider = MailjetProvider("test-key", "test-secret", transport=transport)
    elif provider_kind == "brevo":
        provider = BrevoProvider("test-key", transport=transport)
    else:
        provider = ResendProvider("test-key", transport=transport)

    result = await provider.send_email(email_content)
    await provider.close()

    assert result.provider_message_id == expected_message_id


@pytest.mark.asyncio
async def test_http_provider_marks_timeout_as_ambiguous(email_content: EmailContent) -> None:
    def timeout_request(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("response timed out", request=request)

    provider = ResendProvider("test-key", transport=httpx.MockTransport(timeout_request))

    with pytest.raises(EmailProviderError) as raised_error:
        await provider.send_email(email_content)
    await provider.close()

    assert raised_error.value.kind is ProviderFailureKind.AMBIGUOUS


def test_provider_factory_defaults_to_smtp() -> None:
    provider = create_email_provider()

    assert isinstance(provider, SmtpProvider)
