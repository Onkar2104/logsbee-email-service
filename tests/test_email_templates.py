"""Verify the product template catalog, escaping, validation, and preview behavior."""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.authentication import authenticate_service
from app.core.settings import get_settings
from app.main import create_app
from app.services.email_templates import (
    TEMPLATES,
    EmailProduct,
    TemplateVariables,
    get_template,
    get_template_branding,
    render_template,
)
from app.services.service_authentication import ServiceIdentity


@pytest.mark.parametrize("product", list(EmailProduct))
def test_catalog_renders_all_version_one_templates(product: EmailProduct) -> None:
    branding = get_template_branding(product, get_settings())
    samples = {
        "code": "123456",
        "expires_in_minutes": 5,
        "details": "<script>sample</script>",
        "action_url": "https://example.test/action?first=1&second=2",
        "receipt_number": "RECEIPT-001",
    }
    for template in TEMPLATES[product]:
        variables = TemplateVariables.model_validate(
            {name: samples[name] for name in template.required_variables}
        )
        rendered = render_template(template, variables, branding)
        assert branding.name in rendered.html_body and branding.name in rendered.text_body
        assert "<script>" not in rendered.html_body
        if variables.details is not None:
            assert "&lt;script&gt;" in rendered.html_body
            assert variables.details in rendered.text_body
        if variables.action_url is not None:
            assert "&amp;second=2" in rendered.html_body
            assert variables.action_url in rendered.text_body


def test_template_rejects_invalid_variables_and_versions() -> None:
    with pytest.raises(ValidationError):
        TemplateVariables(action_url="javascript:alert(1)")
    with pytest.raises(ValidationError):
        TemplateVariables.model_validate({"unexpected": "value"})
    template = get_template(EmailProduct.LOGSBEE, "login_otp")
    branding = get_template_branding(EmailProduct.LOGSBEE, get_settings())
    with pytest.raises(ValueError, match="required"):
        render_template(template, TemplateVariables(), branding)
    with pytest.raises(LookupError):
        get_template(EmailProduct.LOGSBEE, template.name, 2)


def test_template_preview_requires_product_access_and_is_not_cached() -> None:
    application = create_app()
    with TestClient(application) as client:
        assert client.get("/api/v1/templates").status_code == 401
        application.dependency_overrides[authenticate_service] = lambda: ServiceIdentity(
            "test-client",
            "logsbee",
            frozenset({"template:read"}),
            "subject",
            "key-id",
        )
        response = client.get("/api/v1/templates")
        assert response.status_code == 200
        assert {template["name"] for template in response.json()} == {
            template.name for template in TEMPLATES[EmailProduct.LOGSBEE]
        }
        preview = client.post(
            "/api/v1/templates/preview",
            json={
                "name": "login_otp",
                "variables": {"code": "123456", "expires_in_minutes": 5},
            },
        )
        assert preview.status_code == 200 and preview.headers["cache-control"] == "no-store"
        assert "123456" in preview.json()["text_body"]
        assert (
            client.post(
                "/api/v1/templates/preview",
                json={
                    "name": "document_sharing",
                    "variables": {},
                },
            ).status_code
            == 404
        )
