"""Authenticated delivery callbacks from the configured email providers."""

import json

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from app.api.authentication import DatabaseSession
from app.core.errors import ApiSuccess, ResponseCode, error_responses
from app.core.payload_encryption import PayloadEncryption
from app.core.settings import get_settings
from app.services.provider_events import (
    WebhookAuthenticationError,
    WebhookProvider,
    parse_callback,
    reconcile_provider_event,
    validate_webhook_signature,
)

router = APIRouter(prefix="/api/v1/webhooks", tags=["webhooks"])
MAX_WEBHOOK_BYTES = 262_144
MAX_EVENT_COUNT = 100


class WebhookResult(BaseModel):
    applied_events: int


class ProviderCallback(BaseModel):
    event: str | None = None
    type: str | None = None
    created_at: str | None = None
    data: dict[str, object] | None = None
    email: str | None = None
    tags: list[str] | None = None
    time: int | str | None = None
    ts: int | str | None = None
    ts_event: int | str | None = None
    hard_bounce: bool | None = None
    mailjet_message_id: str | int | None = Field(default=None, alias="MessageID")
    mailjet_custom_id: str | None = Field(default=None, alias="CustomID")
    brevo_message_id: str | int | None = Field(default=None, alias="message-id")


CALLBACKS = TypeAdapter(list[ProviderCallback])
CALLBACK_SCHEMA = ProviderCallback.model_json_schema()


@router.post(
    "/{provider}",
    description=(
        "Send one event or a batch of provider events. Mailjet uses HTTP Basic, Brevo uses "
        "Bearer authentication, and Resend signs the raw JSON in its Svix headers."
    ),
    responses=error_responses(400, 401, 413, 422, 503),
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "anyOf": [
                            CALLBACK_SCHEMA,
                            {
                                "type": "array",
                                "items": CALLBACK_SCHEMA,
                                "maxItems": MAX_EVENT_COUNT,
                            },
                        ]
                    }
                }
            },
        }
    },
)
async def receive_provider_webhook(
    provider: WebhookProvider,
    request: Request,
    database: DatabaseSession,
) -> ApiSuccess[WebhookResult]:
    body = bytearray()
    async for part in request.stream():
        if len(body) + len(part) > MAX_WEBHOOK_BYTES:
            raise HTTPException(status_code=413, detail="Webhook body exceeds the limit")
        body.extend(part)
    settings = get_settings()
    try:
        validate_webhook_signature(provider, request.headers, bytes(body), settings)
    except WebhookAuthenticationError:
        raise HTTPException(status_code=401, detail="Webhook authentication failed") from None
    try:
        payload = json.loads(body)
    except (ValueError, RecursionError):
        raise HTTPException(status_code=400, detail="Expected a JSON webhook payload") from None
    events = payload if isinstance(payload, list) else [payload]
    if len(events) > MAX_EVENT_COUNT or any(not isinstance(event, dict) for event in events):
        raise HTTPException(status_code=400, detail="Invalid webhook event batch")
    try:
        callbacks = CALLBACKS.validate_python(events)
    except ValidationError:
        raise HTTPException(status_code=400, detail="Invalid webhook event fields") from None
    try:
        encryption = PayloadEncryption.from_settings(settings)
    except ValueError:
        raise HTTPException(
            status_code=503, detail="Webhook reconciliation is unavailable"
        ) from None
    applied = 0
    for callback in callbacks:
        event = parse_callback(provider, callback.model_dump(by_alias=True, exclude_none=True))
        if event is not None and await reconcile_provider_event(
            database, provider, event, encryption
        ):
            applied += 1
    await database.commit()
    return ApiSuccess(
        code=ResponseCode.WEBHOOK_PROCESSED,
        message="Webhook batch processed.",
        data=WebhookResult(applied_events=applied),
    )
