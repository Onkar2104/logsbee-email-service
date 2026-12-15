"""Shared API success and error response contracts."""

import logging
from enum import StrEnum
from typing import Literal

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError
from starlette.exceptions import HTTPException

from app.core.delivery_failures import EmailFailureCode
from app.core.observability import DATABASE_POOL_TIMEOUTS, log_event


class ResponseCode(StrEnum):
    EMAIL_QUEUED = "EMAIL_QUEUED"
    EMAIL_UPDATED = "EMAIL_UPDATED"
    EMAIL_FOUND = "EMAIL_FOUND"
    EMAILS_LISTED = "EMAILS_LISTED"
    PROVIDER_STATUS = "PROVIDER_STATUS"
    PROVIDER_USAGE = "PROVIDER_USAGE"
    WEBHOOK_PROCESSED = "WEBHOOK_PROCESSED"
    INVALID_REQUEST = "INVALID_REQUEST"
    TOKEN_EXPIRED = "TOKEN_EXPIRED"
    UNAUTHORIZED = "UNAUTHORIZED"
    FORBIDDEN = "FORBIDDEN"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    RATE_LIMIT_EXCEEDED = "RATE_LIMIT_EXCEEDED"
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class ApiSuccess[Data](BaseModel):
    success: Literal[True] = True
    code: ResponseCode
    message: str
    data: Data


class ApiError(BaseModel):
    success: Literal[False] = False
    code: ResponseCode
    message: str
    data: None = None


ERROR_CODES = {
    400: ResponseCode.INVALID_REQUEST,
    401: ResponseCode.UNAUTHORIZED,
    403: ResponseCode.FORBIDDEN,
    404: ResponseCode.NOT_FOUND,
    409: ResponseCode.CONFLICT,
    413: ResponseCode.INVALID_REQUEST,
    422: ResponseCode.VALIDATION_ERROR,
    429: ResponseCode.RATE_LIMIT_EXCEEDED,
    500: ResponseCode.INTERNAL_ERROR,
    503: ResponseCode.SERVICE_UNAVAILABLE,
}


def error_responses(*statuses: int) -> dict[int | str, dict[str, object]]:
    messages = {
        400: "Invalid request.",
        401: "A valid credential is required.",
        403: "The calling service does not have permission.",
        404: "The requested resource was not found.",
        409: "The request conflicts with the current email state.",
        413: "Request body exceeds the limit.",
        422: "Request validation failed.",
        429: "The request rate limit was exceeded.",
        500: "An internal operation failed.",
        503: "The service is temporarily unavailable.",
    }
    responses: dict[int | str, dict[str, object]] = {}
    for status in statuses:
        code = ERROR_CODES[status]
        example = ApiError(code=code, message=messages[status]).model_dump(mode="json")
        responses[status] = {
            "model": ApiError,
            "description": messages[status],
            "content": {"application/json": {"example": example}},
        }
    return responses


async def handle_http_error(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, HTTPException)
    message = error.detail if isinstance(error.detail, str) else "Request failed"
    code = ERROR_CODES.get(error.status_code, ResponseCode.INTERNAL_ERROR)
    headers = dict(error.headers or {})
    if error.status_code == 401:
        headers.setdefault("WWW-Authenticate", "Bearer")
        if message == "Service token has expired":
            code = ResponseCode.TOKEN_EXPIRED
    body = ApiError(code=code, message=message)
    return JSONResponse(
        body.model_dump(mode="json"), status_code=error.status_code, headers=headers
    )


async def handle_validation_error(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, RequestValidationError)
    body = ApiError(code=ResponseCode.VALIDATION_ERROR, message="Request validation failed")
    return JSONResponse(body.model_dump(mode="json"), status_code=422)


async def handle_database_error(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, SQLAlchemyError)
    if isinstance(error, SQLAlchemyTimeoutError):
        DATABASE_POOL_TIMEOUTS.inc()
    code = EmailFailureCode.QUEUE_DATABASE_ERROR
    log_event(
        "email_api_database_error",
        logging.WARNING,
        failure_code=code.value,
        detail="An email API database operation failed.",
    )
    body = ApiError(code=ResponseCode.SERVICE_UNAVAILABLE, message="Database operation failed")
    return JSONResponse(body.model_dump(mode="json"), status_code=503)
