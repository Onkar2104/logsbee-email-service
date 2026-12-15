"""FastAPI application factory and ASGI application."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from app.api.emails import router as email_router
from app.api.health import router as health_router
from app.api.metrics import router as metrics_router
from app.api.provider_webhooks import router as webhook_router
from app.api.providers import router as provider_router
from app.api.templates import router as template_router
from app.core.errors import handle_database_error, handle_http_error, handle_validation_error
from app.core.observability import RequestObservability, logger
from app.core.request_limits import RequestBodyLimit
from app.core.settings import get_settings


@asynccontextmanager
async def api_lifespan(application: FastAPI) -> AsyncIterator[None]:
    if logger.hasHandlers():
        yield
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    try:
        yield
    finally:
        logger.removeHandler(handler)


def create_app() -> FastAPI:
    """Create the configured FastAPI application."""
    settings = get_settings()
    logger.setLevel(settings.log_level)
    application = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="Durable, authenticated email delivery API for LogsBee products.",
        lifespan=api_lifespan,
    )
    application.include_router(health_router)
    application.include_router(template_router)
    application.include_router(email_router)
    application.include_router(provider_router)
    application.include_router(webhook_router)
    application.include_router(metrics_router)
    application.add_middleware(RequestBodyLimit, maximum_bytes=settings.email_api_max_body_bytes)
    application.add_middleware(
        RequestObservability, log_timings=settings.performance_timing_enabled
    )
    application.add_exception_handler(HTTPException, handle_http_error)
    application.add_exception_handler(RequestValidationError, handle_validation_error)
    application.add_exception_handler(SQLAlchemyError, handle_database_error)
    return application


app = create_app()
