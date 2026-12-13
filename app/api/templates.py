"""Product-scoped template discovery and previews."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.api.authentication import require_service_permission
from app.core.errors import error_responses
from app.core.settings import get_settings
from app.services.email_templates import (
    TEMPLATES,
    EmailProduct,
    RenderedEmail,
    TemplateLanguage,
    TemplateVariables,
    get_template,
    get_template_branding,
    render_template,
)
from app.services.service_authentication import ServiceIdentity

router = APIRouter(prefix="/api/v1/templates", tags=["templates"])
TemplateReader = Annotated[ServiceIdentity, Depends(require_service_permission("template:read"))]


class TemplateSummary(BaseModel):
    name: str
    version: int
    language: TemplateLanguage
    required_variables: tuple[str, ...]


class TemplatePreviewRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[a-z][a-z0-9_]*$")
    version: int = Field(default=1, ge=1)
    language: TemplateLanguage = TemplateLanguage.ENGLISH
    variables: TemplateVariables


def get_template_product(identity: ServiceIdentity) -> EmailProduct:
    try:
        return EmailProduct(identity.product)
    except ValueError:
        raise HTTPException(status_code=403, detail="Product has no template catalog") from None


@router.get(
    "",
    response_model=list[TemplateSummary],
    summary="List the authorized product templates",
    responses=error_responses(401, 403, 429, 503),
)
async def list_templates(identity: TemplateReader) -> list[TemplateSummary]:
    return [
        TemplateSummary(
            name=template.name,
            version=template.version,
            language=template.language,
            required_variables=template.required_variables,
        )
        for template in TEMPLATES[get_template_product(identity)]
    ]


@router.post(
    "/preview",
    response_model=RenderedEmail,
    summary="Preview HTML and plain text without sending",
    responses=error_responses(401, 403, 404, 413, 422, 429, 503),
)
async def preview_template(
    request: TemplatePreviewRequest, identity: TemplateReader
) -> JSONResponse:
    product = get_template_product(identity)
    try:
        template = get_template(product, request.name, request.version, request.language)
    except LookupError:
        raise HTTPException(status_code=404, detail="Email template was not found") from None
    try:
        rendered = render_template(
            template, request.variables, get_template_branding(product, get_settings())
        )
    except ValueError:
        raise HTTPException(status_code=422, detail="Template variables are invalid") from None
    return JSONResponse(
        content={
            "subject": rendered.subject,
            "html_body": rendered.html_body,
            "text_body": rendered.text_body,
        },
        headers={"Cache-Control": "no-store"},
    )
