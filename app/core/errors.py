"""Typed API error definitions and response formatting."""

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel


class ApiError(BaseModel):
    """Stable API error payload."""

    code: str
    message: str


async def handle_api_error(request: Request, error: Exception) -> JSONResponse:
    """Convert known application errors into a typed response."""
    del request
    if isinstance(error, PermissionError):
        error_response = ApiError(code="FORBIDDEN", message=str(error))
        return JSONResponse(status_code=403, content=error_response.model_dump())
    return JSONResponse(
        status_code=401,
        content=ApiError(code="UNAUTHORIZED", message="Service authentication failed").model_dump(),
    )

