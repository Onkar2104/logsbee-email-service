"""Authenticated email submission, status, and delivery management."""

import logging
from base64 import b64decode, b64encode
from binascii import Error as Base64Error
from datetime import UTC, datetime, timedelta
from time import perf_counter
from typing import Annotated, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from jinja2 import TemplateError
from pydantic import AwareDatetime, BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import select, tuple_
from starlette.responses import Response

from app.api.authentication import DatabaseSession, require_service_permission
from app.core.delivery_failures import EmailFailureCode, safe_provider_code
from app.core.errors import ApiSuccess, ResponseCode, error_responses
from app.core.observability import STAGE_DURATION, log_event
from app.core.payload_encryption import PayloadEncryption
from app.core.settings import get_settings
from app.database.session import session_factory
from app.models import QueuedEmail
from app.models.email_queue import EmailPriority, EmailStatus
from app.providers.base import EmailContent, PdfAttachment
from app.services.email_queue import EmailQueue, EmailSubmission, IdempotencyConflict, RetryPolicy
from app.services.email_templates import (
    EmailProduct,
    TemplateLanguage,
    TemplateVariables,
    get_template,
    get_template_branding,
    render_template,
)
from app.services.service_authentication import ServiceIdentity

router = APIRouter(prefix="/api/v1/emails", tags=["emails"])
EmailSender = Annotated[ServiceIdentity, Depends(require_service_permission("email:send"))]
EmailReader = Annotated[ServiceIdentity, Depends(require_service_permission("email:read"))]
EmailOperator = Annotated[ServiceIdentity, Depends(require_service_permission("email:manage"))]
EmailPriorityName = Literal["normal", "high", "critical"]
SUBMISSION_ERRORS = error_responses(400, 401, 403, 409, 413, 422, 429, 500, 503)
STATUS_ERRORS = error_responses(401, 403, 404, 409, 422, 429, 503)
MAX_RECEIPT_PDF_BYTES = 256 * 1024


class ReceiptAttachmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    filename: str = Field(
        pattern=r"^[A-Za-z0-9_-]{1,100}\.pdf$",
        description="PDF filename matching the submitted receipt number.",
    )
    content_base64: str = Field(
        min_length=8,
        max_length=4 * ((MAX_RECEIPT_PDF_BYTES + 2) // 3),
        repr=False,
        description="A standard base64 PDF, up to 256 KiB before encoding.",
    )

    @field_validator("content_base64")
    @classmethod
    def validate_pdf(cls, value: str) -> str:
        try:
            content = b64decode(value, validate=True)
        except (Base64Error, ValueError):
            raise ValueError("Receipt attachment encoding is invalid") from None
        if not content.startswith(b"%PDF-") or len(content) > MAX_RECEIPT_PDF_BYTES:
            raise ValueError("Receipt attachment must be a PDF of at most 256 KiB")
        return b64encode(content).decode("ascii")


class EmailRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    idempotency_key: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    recipient: EmailStr
    template_name: str = Field(min_length=1, max_length=80, pattern=r"^[a-z][a-z0-9_]*$")
    template_version: int = Field(default=1, ge=1)
    language: TemplateLanguage = TemplateLanguage.ENGLISH
    variables: TemplateVariables = Field(default_factory=TemplateVariables)
    priority: EmailPriorityName = "normal"
    scheduled_at: AwareDatetime | None = None
    expires_at: AwareDatetime | None = None
    attachment: ReceiptAttachmentRequest | None = Field(
        default=None, repr=False, description="Required for the DocsBee payment receipt template."
    )


class BulkEmailRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    emails: list[EmailRequest] = Field(min_length=1, max_length=100)


class EmailStatusData(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "email_id": "550e8400-e29b-41d4-a716-446655440000",
                    "status": "queued",
                    "priority": "critical",
                    "attempt_count": 0,
                    "created_at": "2026-12-13T00:00:00Z",
                    "scheduled_at": None,
                }
            ]
        }
    )

    email_id: UUID
    status: EmailStatus
    priority: EmailPriorityName
    attempt_count: int
    created_at: datetime
    scheduled_at: datetime | None

    @classmethod
    def from_email(cls, email: QueuedEmail) -> Self:
        priority: EmailPriorityName = ("normal", "high", "critical")[email.priority]
        return cls(
            email_id=email.id,
            status=EmailStatus(email.status),
            priority=priority,
            attempt_count=email.attempt_count,
            created_at=email.created_at,
            scheduled_at=email.scheduled_at,
        )


class EmailFailureDetails(BaseModel):
    code: EmailFailureCode
    detail: str = Field(description="Service-written description of the failure.")
    provider_http_status: int | None = Field(
        default=None, ge=100, le=599, description="HTTP status returned by the provider."
    )
    provider_code: str | None = Field(
        default=None,
        max_length=40,
        description="Recognized provider error code or SMTP reply code.",
    )


class EmailReadStatusData(EmailStatusData):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "email_id": "550e8400-e29b-41d4-a716-446655440000",
                    "status": "failed",
                    "priority": "critical",
                    "attempt_count": 1,
                    "created_at": "2026-12-13T00:00:00Z",
                    "scheduled_at": None,
                    "failure": {
                        "code": "recipient_domain_blocked",
                        "detail": EmailFailureCode.RECIPIENT_DOMAIN_BLOCKED.detail,
                        "provider_http_status": None,
                        "provider_code": None,
                    },
                }
            ]
        }
    )

    failure: EmailFailureDetails | None = Field(
        default=None,
        description="Latest known delivery failure. Older records may have no details.",
    )

    @classmethod
    def from_email(cls, email: QueuedEmail) -> Self:
        data = super().from_email(email)
        if email.failure_code is not None:
            code = EmailFailureCode(email.failure_code)
            data.failure = EmailFailureDetails(
                code=code,
                detail=code.detail,
                provider_http_status=email.failure_http_status,
                provider_code=safe_provider_code(email.failure_provider_code),
            )
        return data


class EmailPage(BaseModel):
    emails: list[EmailReadStatusData]
    next_cursor: UUID | None


def get_email_queue() -> EmailQueue:
    settings = get_settings()
    try:
        encryption = PayloadEncryption.from_settings(settings)
    except ValueError:
        raise HTTPException(status_code=503, detail="Email queue is unavailable") from None
    return EmailQueue(
        session_factory,
        encryption,
        RetryPolicy(
            settings.email_max_retries,
            settings.email_retry_initial_seconds,
            settings.email_retry_max_seconds,
        ),
        settings.email_worker_lease_seconds,
    )


Queue = Annotated[EmailQueue, Depends(get_email_queue)]


def build_submission(request: EmailRequest, identity: ServiceIdentity) -> EmailSubmission:
    if identity.client_id is None:
        raise HTTPException(status_code=403, detail="Service client is not registered")
    settings = get_settings()
    try:
        product = EmailProduct(identity.product)
        template = get_template(
            product, request.template_name, request.template_version, request.language
        )
        rendered = render_template(
            template, request.variables, get_template_branding(product, settings)
        )
    except (ValueError, LookupError):
        log_template_failure(logging.WARNING)
        raise HTTPException(
            status_code=422, detail="Template or template variables are invalid"
        ) from None
    except TemplateError:
        log_template_failure(logging.ERROR)
        raise HTTPException(status_code=500, detail="Email template rendering failed") from None
    attachment = None
    if product is EmailProduct.DOCSBEE and template.name == "payment_receipt":
        if (
            request.attachment is None
            or request.attachment.filename != f"{request.variables.receipt_number}.pdf"
        ):
            raise HTTPException(status_code=422, detail="A matching receipt PDF is required")
        attachment = PdfAttachment(request.attachment.filename, request.attachment.content_base64)
    elif request.attachment is not None:
        raise HTTPException(status_code=422, detail="This template does not accept an attachment")
    priority = EmailPriority[request.priority.upper()]
    if template.is_otp:
        duration = request.variables.expires_in_minutes
        assert duration is not None
        if request.scheduled_at is not None or request.expires_at is None:
            raise HTTPException(
                status_code=422, detail="OTP emails require an immediate delivery window"
            )
        if request.expires_at > datetime.now(UTC) + timedelta(minutes=duration):
            raise HTTPException(
                status_code=422, detail="OTP expires after the declared delivery window"
            )
        priority = EmailPriority.CRITICAL
    return EmailSubmission(
        identity.client_id,
        identity.product,
        request.idempotency_key,
        EmailContent(
            (request.recipient,),
            rendered.subject,
            settings.smtp_from_email,
            settings.smtp_from_name,
            html_body=rendered.html_body,
            text_body=rendered.text_body,
            attachment=attachment,
        ),
        priority,
        request.scheduled_at,
        request.expires_at,
    )


def log_template_failure(level: int) -> None:
    code = EmailFailureCode.TEMPLATE_RENDERING_FAILED
    log_event("email_template_rendering_failed", level, failure_code=code.value, detail=code.detail)


async def enqueue_emails(
    requests: list[EmailRequest],
    identity: ServiceIdentity,
    database: DatabaseSession,
    queue: EmailQueue,
) -> list[EmailStatusData]:
    with STAGE_DURATION.labels("template_rendering").time():
        submissions = [build_submission(request, identity) for request in requests]
    started = perf_counter()
    try:
        emails = [
            EmailStatusData.from_email(email)
            for email in await queue.submit_many(database, submissions)
        ]
    except IdempotencyConflict:
        raise HTTPException(
            status_code=409, detail="Idempotency key already belongs to another email"
        ) from None
    except ValueError:
        raise HTTPException(status_code=422, detail="Email delivery schedule is invalid") from None
    with STAGE_DURATION.labels("queue_transaction_commit").time():
        await database.commit()
    STAGE_DURATION.labels("queue_insertion").observe(perf_counter() - started)
    return emails


@router.post(
    "/send",
    status_code=202,
    responses=SUBMISSION_ERRORS,
    summary="Queue a transactional email",
    description="Requires email:send. HTTP 202 confirms durable queue acceptance.",
)
async def send_email(
    request: EmailRequest,
    identity: EmailSender,
    database: DatabaseSession,
    queue: Queue,
) -> ApiSuccess[EmailStatusData]:
    emails = await enqueue_emails([request], identity, database, queue)
    return ApiSuccess(
        code=ResponseCode.EMAIL_QUEUED, message="Email queued successfully.", data=emails[0]
    )


@router.post(
    "/bulk",
    status_code=202,
    responses=SUBMISSION_ERRORS,
    summary="Queue a batch of transactional emails",
    description="Requires email:send. HTTP 202 confirms durable acceptance of the batch.",
)
async def send_bulk_emails(
    request: BulkEmailRequest,
    identity: EmailSender,
    database: DatabaseSession,
    queue: Queue,
) -> ApiSuccess[list[EmailStatusData]]:
    emails = await enqueue_emails(request.emails, identity, database, queue)
    return ApiSuccess(
        code=ResponseCode.EMAIL_QUEUED, message="Emails queued successfully.", data=emails
    )


async def get_owned_email(
    database: DatabaseSession,
    identity: ServiceIdentity,
    email_id: UUID,
    *,
    lock: bool = False,
) -> QueuedEmail:
    query = select(QueuedEmail).where(
        QueuedEmail.id == email_id,
        QueuedEmail.product == identity.product,
        QueuedEmail.service_client_id == identity.client_id,
    )
    if lock:
        query = query.with_for_update()
    with STAGE_DURATION.labels("email_lookup").time():
        email = await database.scalar(query)
    if email is None:
        raise HTTPException(status_code=404, detail="Email was not found")
    return email


@router.get(
    "",
    responses=STATUS_ERRORS,
    description="Requires email:read. Lists owned emails with safe delivery failure details.",
)
async def list_emails(
    response: Response,
    identity: EmailReader,
    database: DatabaseSession,
    limit: Annotated[int | None, Query(ge=1, le=100)] = None,
    cursor: UUID | None = None,
) -> ApiSuccess[EmailPage]:
    page_size = limit or get_settings().email_default_page_size
    query = (
        select(QueuedEmail)
        .where(
            QueuedEmail.product == identity.product,
            QueuedEmail.service_client_id == identity.client_id,
        )
        .order_by(QueuedEmail.created_at.desc(), QueuedEmail.id.desc())
        .limit(page_size + 1)
    )
    if cursor is not None:
        after = await get_owned_email(database, identity, cursor)
        query = query.where(
            tuple_(QueuedEmail.created_at, QueuedEmail.id) < (after.created_at, after.id)
        )
    matched = list(await database.scalars(query))
    page = matched[:page_size]
    response.headers["Cache-Control"] = "no-store"
    return ApiSuccess(
        code=ResponseCode.EMAILS_LISTED,
        message="Emails retrieved.",
        data=EmailPage(
            emails=[EmailReadStatusData.from_email(email) for email in page],
            next_cursor=page[-1].id if len(matched) > page_size else None,
        ),
    )


@router.get(
    "/{email_id}",
    responses=STATUS_ERRORS,
    description="Requires email:read. Returns the owned email and any known delivery failure.",
)
async def get_email_status(
    email_id: UUID,
    response: Response,
    identity: EmailReader,
    database: DatabaseSession,
) -> ApiSuccess[EmailReadStatusData]:
    email = await get_owned_email(database, identity, email_id)
    response.headers["Cache-Control"] = "no-store"
    return ApiSuccess(
        code=ResponseCode.EMAIL_FOUND,
        message="Email retrieved.",
        data=EmailReadStatusData.from_email(email),
    )


@router.post("/{email_id}/cancel", responses=STATUS_ERRORS)
async def cancel_email(
    email_id: UUID,
    identity: EmailOperator,
    database: DatabaseSession,
    queue: Queue,
) -> ApiSuccess[EmailStatusData]:
    email = await get_owned_email(database, identity, email_id, lock=True)
    if not await queue.cancel(database, email.id, identity.product, identity.client_id):
        raise HTTPException(status_code=409, detail="Email can no longer be cancelled")
    data = EmailStatusData.from_email(email)
    await database.commit()
    log_event("email_cancelled", email_id=str(email_id))
    return ApiSuccess(code=ResponseCode.EMAIL_UPDATED, message="Email cancelled.", data=data)


@router.post("/{email_id}/retry", responses=STATUS_ERRORS)
async def retry_email(
    email_id: UUID,
    identity: EmailOperator,
    database: DatabaseSession,
    queue: Queue,
) -> ApiSuccess[EmailStatusData]:
    email = await get_owned_email(database, identity, email_id, lock=True)
    if not await queue.retry(database, email):
        raise HTTPException(
            status_code=409, detail="Email cannot be retried. Submit a new authorized request."
        )
    data = EmailStatusData.from_email(email)
    await database.commit()
    log_event("email_retry_requested", email_id=str(email_id))
    return ApiSuccess(code=ResponseCode.EMAIL_UPDATED, message="Email retry requested.", data=data)
