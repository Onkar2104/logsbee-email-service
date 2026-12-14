"""Verify caller-specific templates and receipt attachment constraints."""

from base64 import b64encode
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.emails import EmailRequest, build_submission
from app.models.email_queue import EmailPriority
from app.services.email_queue import EMAIL_CONTENT
from app.services.service_authentication import ServiceIdentity

RECEIPT_PDF = b"%PDF-1.4\nsynthetic receipt"


def service_identity(product: str) -> ServiceIdentity:
    return ServiceIdentity(
        f"{product}-test",
        product,
        frozenset({"email:send"}),
        f"{product}-test",
        "test-key",
        uuid4(),
    )


@pytest.mark.parametrize(
    "template", ["email_verification_otp", "password_change_otp", "employee_invitation_otp"]
)
def test_caller_otp_templates_enforce_critical_priority_and_expiry(template: str) -> None:
    expires_at = datetime.now(UTC) + timedelta(minutes=4)
    request = EmailRequest.model_validate(
        {
            "idempotency_key": "test-otp",
            "recipient": "recipient@example.com",
            "template_name": template,
            "variables": {"code": "123456", "expires_in_minutes": 5},
            "expires_at": expires_at,
        }
    )
    submission = build_submission(request, service_identity("logsbee"))
    assert submission.priority is EmailPriority.CRITICAL
    assert submission.expires_at == expires_at
    assert "123456" in (submission.content.text_body or "")
    with pytest.raises(HTTPException, match="Template or template variables are invalid"):
        build_submission(request, service_identity("docsbee"))
    with pytest.raises(HTTPException, match="delivery window"):
        build_submission(
            request.model_copy(update={"expires_at": None}), service_identity("logsbee")
        )


def test_receipt_contract_binds_the_pdf_to_docsbee_and_the_receipt_number() -> None:
    encoded_pdf = b64encode(RECEIPT_PDF).decode("ascii")
    payload = {
        "idempotency_key": "test-receipt",
        "recipient": "recipient@example.com",
        "template_name": "payment_receipt",
        "variables": {"receipt_number": "RECEIPT-001"},
        "attachment": {"filename": "RECEIPT-001.pdf", "content_base64": encoded_pdf},
    }
    request = EmailRequest.model_validate(payload)
    identity = service_identity("docsbee")
    submission = build_submission(request, identity)
    assert submission.content.subject == "Payment receipt RECEIPT-001"
    serialized = EMAIL_CONTENT.dump_json(submission.content)
    restored = EMAIL_CONTENT.validate_json(serialized)
    assert restored.attachment is not None
    assert restored.attachment.filename == "RECEIPT-001.pdf"
    assert restored.attachment.content_base64 == encoded_pdf
    with pytest.raises(HTTPException, match="matching receipt"):
        build_submission(request.model_copy(update={"attachment": None}), identity)
    with pytest.raises(HTTPException, match="Template or template variables are invalid"):
        build_submission(request, service_identity("logsbee"))
    with pytest.raises(ValidationError, match="must be a PDF"):
        EmailRequest.model_validate(
            {
                **payload,
                "attachment": {"filename": "RECEIPT-001.pdf", "content_base64": "YWJjZGVm"},
            }
        )
    with pytest.raises(HTTPException, match="does not accept an attachment"):
        build_submission(
            EmailRequest.model_validate(
                {
                    **payload,
                    "template_name": "payment_reminder",
                    "variables": {"details": "Due today"},
                }
            ),
            identity,
        )
