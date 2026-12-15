"""Offline tests for provider interfaces and HTTP response handling."""

import json
import logging
import smtplib
import ssl
from base64 import b64encode
from dataclasses import replace
from email.message import EmailMessage
from unittest.mock import Mock

import httpx
import pytest

from app.core.delivery_failures import EmailFailureCode
from app.core.settings import Settings
from app.providers.base import (
    EmailContent,
    EmailProvider,
    EmailProviderError,
    PdfAttachment,
    ProviderFailureKind,
)
from app.providers.brevo import BrevoProvider
from app.providers.factory import (
    configured_provider_names,
    create_email_provider,
    create_email_providers,
)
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
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=response_body))
    provider: EmailProvider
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
    assert raised_error.value.failure.code is EmailFailureCode.PROVIDER_TIMEOUT


@pytest.mark.asyncio
async def test_smtp_provider_sends_without_blocking_the_event_loop(
    email_content: EmailContent,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = SmtpProvider(
        host="localhost",
        port=1025,
        username="",
        password="",
        security="none",
        timeout_seconds=1,
    )
    sent: list[tuple[object, EmailContent]] = []

    def record_message(message: object, content: EmailContent) -> None:
        sent.append((message, content))

    monkeypatch.setattr(provider, "_send_blocking", record_message)

    result = await provider.send_email(email_content)

    assert result.provider_name == "smtp"
    assert sent[0][1].sender_email == "no-reply@example.test"


def test_smtp_requires_tls_for_authentication() -> None:
    with pytest.raises(ValueError, match="SMTP authentication requires STARTTLS or SSL"):
        SmtpProvider(
            host="localhost",
            port=1025,
            username="test-user",
            password="test-password",
            security="none",
            timeout_seconds=1,
        )


@pytest.mark.parametrize("provider_kind", ["mailjet", "brevo", "resend", "smtp"])
async def test_providers_preserve_receipt_pdf_attachment(
    provider_kind: str, email_content: EmailContent, monkeypatch: pytest.MonkeyPatch
) -> None:
    pdf = b"%PDF-1.4\nsynthetic receipt"
    filename = "RECEIPT-001.pdf"
    encoded_pdf = b64encode(pdf).decode("ascii")
    email = replace(email_content, attachment=PdfAttachment(filename, encoded_pdf))

    def handle_http(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        if provider_kind == "mailjet":
            assert payload["Messages"][0]["Attachments"] == [
                {
                    "ContentType": "application/pdf",
                    "Filename": filename,
                    "Base64Content": encoded_pdf,
                }
            ]
            return httpx.Response(200, json={"Messages": [{"To": [{"MessageID": "receipt"}]}]})
        if provider_kind == "brevo":
            assert payload["attachment"] == [{"name": filename, "content": encoded_pdf}]
            return httpx.Response(200, json={"messageId": "receipt"})
        assert payload["attachments"] == [{"filename": filename, "content": encoded_pdf}]
        return httpx.Response(200, json={"id": "receipt"})

    transport = httpx.MockTransport(handle_http)
    provider: EmailProvider
    if provider_kind == "mailjet":
        provider = MailjetProvider("test-key", "test-secret", transport=transport)
    elif provider_kind == "brevo":
        provider = BrevoProvider("test-key", transport=transport)
    elif provider_kind == "resend":
        provider = ResendProvider("test-key", transport=transport)
    else:
        provider = create_email_provider(Settings(_env_file=None, email_provider="smtp"))

        def record_attachment(message: EmailMessage, _: EmailContent) -> None:
            attachment = next(message.iter_attachments())
            assert attachment.get_filename() == filename
            assert attachment.get_content_type() == "application/pdf"
            assert attachment.get_payload(decode=True) == pdf

        monkeypatch.setattr(provider, "_send_blocking", record_attachment)
    try:
        await provider.send_email(email)
    finally:
        await provider.close()


@pytest.mark.parametrize(
    ("reply_code", "expected_kind"),
    [(450, ProviderFailureKind.RETRYABLE), (550, ProviderFailureKind.PERMANENT)],
)
async def test_smtp_classifies_recipient_rejections(
    reply_code: int,
    expected_kind: ProviderFailureKind,
    email_content: EmailContent,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = create_email_provider(Settings(_env_file=None, email_provider="smtp"))

    def reject_recipient(message: object, content: EmailContent) -> None:
        raise smtplib.SMTPRecipientsRefused({content.recipients[0]: (reply_code, b"test reply")})

    monkeypatch.setattr(provider, "_send_blocking", reject_recipient)
    with pytest.raises(EmailProviderError) as raised_error:
        await provider.send_email(email_content)

    assert raised_error.value.kind is expected_kind


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "expected_kind"),
    [(429, ProviderFailureKind.RETRYABLE), (401, ProviderFailureKind.PERMANENT)],
)
async def test_http_provider_classifies_provider_rejections(
    status_code: int,
    expected_kind: ProviderFailureKind,
    email_content: EmailContent,
) -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(status_code, json={"error": "test"})
    )
    provider = ResendProvider("test-key", transport=transport)

    with pytest.raises(EmailProviderError) as raised_error:
        await provider.send_email(email_content)
    await provider.close()

    assert raised_error.value.kind is expected_kind


@pytest.mark.parametrize(
    ("provider_name", "payload", "expected_code"),
    [
        ("brevo", {"code": "invalid_parameter"}, "invalid_parameter"),
        ("resend", {"name": "validation_error"}, "validation_error"),
        ("mailjet", {"Messages": [{"Errors": [{"ErrorCode": "mj-0003"}]}]}, "mj-0003"),
    ],
)
async def test_provider_keeps_recognized_error_codes_from_documented_fields(
    provider_name: str,
    payload: dict[str, object],
    expected_code: str,
    email_content: EmailContent,
) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(400, json=payload))
    provider: EmailProvider
    if provider_name == "mailjet":
        provider = MailjetProvider("test-key", "test-secret", transport=transport)
    elif provider_name == "brevo":
        provider = BrevoProvider("test-key", transport=transport)
    else:
        provider = ResendProvider("test-key", transport=transport)
    try:
        with pytest.raises(EmailProviderError) as raised_error:
            await provider.send_email(email_content)
    finally:
        await provider.close()
    failure = raised_error.value.failure
    assert failure.code is EmailFailureCode.PROVIDER_HTTP_ERROR
    assert failure.http_status == 400 and failure.provider_code == expected_code


def test_provider_factory_defaults_to_smtp() -> None:
    provider = create_email_provider(Settings(_env_file=None, email_provider="smtp"))

    assert isinstance(provider, SmtpProvider)


@pytest.mark.parametrize(
    ("brevo_key", "resend_key", "expected"),
    [
        ("", "", ("smtp", "mailjet")),
        ("   ", "   ", ("smtp", "mailjet")),
        ("fixture-brevo-key", "", ("smtp", "brevo", "mailjet")),
        ("", "fixture-resend-key", ("smtp", "mailjet", "resend")),
        ("fixture-brevo-key", "fixture-resend-key", ("smtp", "brevo", "mailjet", "resend")),
    ],
)
async def test_optional_api_backups_require_credentials(
    brevo_key: str, resend_key: str, expected: tuple[str, ...]
) -> None:
    settings = Settings(
        _env_file=None,
        email_provider="smtp",
        email_failover_enabled=True,
        email_failover_providers=["brevo", "mailjet", "resend", "brevo", "mock", "smtp"],
        mailjet_api_key="fixture-mailjet-key",
        mailjet_api_secret="fixture-mailjet-secret",
        brevo_api_key=brevo_key,
        resend_api_key=resend_key,
    )

    assert configured_provider_names(settings) == expected
    providers = create_email_providers(settings)
    try:
        assert tuple(provider.provider_name for provider in providers) == expected
    finally:
        for provider in providers:
            await provider.close()


def test_primary_brevo_still_requires_its_key() -> None:
    settings = Settings(_env_file=None, email_provider="brevo", brevo_api_key="")

    with pytest.raises(ValueError, match="BREVO_API_KEY is required"):
        create_email_providers(settings)


@pytest.mark.parametrize(
    ("method", "error", "stage", "expected_kind", "smtp_code"),
    [
        (
            "login",
            smtplib.SMTPServerDisconnected("private-server-detail"),
            "authentication",
            ProviderFailureKind.RETRYABLE,
            None,
        ),
        (
            "login",
            smtplib.SMTPAuthenticationError(454, b"private-server-detail"),
            "authentication",
            ProviderFailureKind.RETRYABLE,
            454,
        ),
        (
            "login",
            smtplib.SMTPAuthenticationError(535, b"private-server-detail"),
            "authentication",
            ProviderFailureKind.PERMANENT,
            535,
        ),
        (
            "starttls",
            ssl.SSLCertVerificationError("private-server-detail"),
            "starttls",
            ProviderFailureKind.PERMANENT,
            None,
        ),
    ],
)
async def test_smtp_reports_setup_failure_without_exposing_credentials(
    email_content: EmailContent,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    method: str,
    error: OSError,
    stage: str,
    expected_kind: ProviderFailureKind,
    smtp_code: int | None,
) -> None:
    connection = Mock(spec=smtplib.SMTP)
    getattr(connection, method).side_effect = error
    monkeypatch.setattr(smtplib, "SMTP", Mock(return_value=connection))
    provider = SmtpProvider(
        host="smtp.example.test",
        port=587,
        username="private-login",
        password="private-password",
        security="starttls",
        timeout_seconds=1,
    )

    with caplog.at_level(logging.INFO, logger="logsbee_email"):
        with pytest.raises(EmailProviderError) as raised_error:
            await provider.send_email(email_content)

    assert raised_error.value.kind is expected_kind
    assert raised_error.value.__cause__ is None
    if stage == "authentication":
        failure = raised_error.value.failure
        if smtp_code is None:
            assert failure.code is EmailFailureCode.PROVIDER_NETWORK_ERROR
            assert failure.provider_code is None
        else:
            assert failure.code is EmailFailureCode.PROVIDER_AUTHENTICATION_FAILED
            assert failure.provider_code == str(smtp_code)
    connection.send_message.assert_not_called()
    connection.close.assert_called_once()
    tls_context = connection.starttls.call_args.kwargs["context"]
    assert tls_context.check_hostname and tls_context.verify_mode == ssl.CERT_REQUIRED
    if stage == "starttls":
        connection.login.assert_not_called()
    [event] = [
        json.loads(record.message) for record in caplog.records if record.name == "logsbee_email"
    ]
    assert event["event"] == "smtp_setup_failed"
    assert event["stage"] == stage
    assert event["failure_kind"] == expected_kind
    assert event["error_type"] == type(error).__name__
    assert event.get("smtp_code") == smtp_code
    for private_value in ("private-server-detail", "private-login", "private-password"):
        assert private_value not in caplog.text


async def test_smtp_reuses_a_healthy_connection_without_resending_after_disconnect(
    email_content: EmailContent,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = Mock(spec=smtplib.SMTP)
    connection.noop.return_value = (250, b"OK")
    constructor = Mock(return_value=connection)
    monkeypatch.setattr(smtplib, "SMTP", constructor)
    provider = SmtpProvider(
        host="127.0.0.1",
        port=1025,
        username="",
        password="",
        security="none",
        timeout_seconds=1,
        requests_per_second=1000,
    )
    try:
        await provider.send_email(email_content)
        await provider.send_email(email_content)
        constructor.assert_called_once()
        connection.noop.assert_called_once()
        connection.send_message.side_effect = smtplib.SMTPServerDisconnected("after send")
        with pytest.raises(EmailProviderError) as raised_error:
            await provider.send_email(email_content)
        assert raised_error.value.kind is ProviderFailureKind.AMBIGUOUS
        constructor.assert_called_once()
        connection.close.assert_called_once()
    finally:
        await provider.close()
