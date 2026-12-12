"""Authenticated delivery callbacks from the configured email providers."""

import json

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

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


@router.post("/{provider}", responses=error_responses(400, 401, 413, 422, 503))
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
        encryption = PayloadEncryption(settings.email_encryption_key)
    except ValueError:
        raise HTTPException(
            status_code=503, detail="Webhook reconciliation is unavailable"
        ) from None
    applied = 0
    for raw in events:
        event = parse_callback(provider, raw)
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
