"""Versioned transactional templates and strict rendering."""

from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.core.settings import Settings


class EmailProduct(StrEnum):
    LOGSBEE = "logsbee"
    DOCSBEE = "docsbee"


class TemplateLanguage(StrEnum):
    ENGLISH = "en"


class TemplateVariables(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    code: Annotated[str | None, Field(pattern=r"^[A-Za-z0-9]{4,12}$")] = None
    expires_in_minutes: Annotated[int | None, Field(strict=True, ge=1, le=120)] = None
    details: Annotated[str | None, Field(min_length=1, max_length=2000)] = None
    action_url: Annotated[str | None, Field(max_length=2048)] = None
    receipt_number: Annotated[str | None, Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")] = None

    @model_validator(mode="after")
    def validate_action_url(self) -> "TemplateVariables":
        if self.action_url is not None:
            validate_secure_url(self.action_url)
        return self


class TemplateBranding(BaseModel):
    name: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    color: Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$")]
    logo_url: str | None = None

    @model_validator(mode="after")
    def validate_logo_url(self) -> "TemplateBranding":
        if self.logo_url:
            validate_secure_url(self.logo_url)
        return self


@dataclass(frozen=True)
class EmailTemplate:
    name: str
    subject: str
    introduction: str
    action_label: str | None = None
    required_variables: tuple[str, ...] = ()
    version: int = 1
    language: TemplateLanguage = TemplateLanguage.ENGLISH

    @property
    def is_otp(self) -> bool:
        return "code" in self.required_variables


@dataclass(frozen=True)
class RenderedEmail:
    subject: str
    html_body: str
    text_body: str


OTP_FIELDS = ("code", "expires_in_minutes")

TEMPLATES: dict[EmailProduct, tuple[EmailTemplate, ...]] = {
    EmailProduct.LOGSBEE: (
        EmailTemplate(
            "registration_otp",
            "Verify your email",
            "Use this code to finish registration.",
            required_variables=OTP_FIELDS,
        ),
        EmailTemplate(
            "login_otp",
            "Your sign-in code",
            "Use this code to sign in.",
            required_variables=OTP_FIELDS,
        ),
        EmailTemplate(
            "email_verification_otp",
            "Verify your email address",
            "Use this code to verify the email address on your account.",
            required_variables=OTP_FIELDS,
        ),
        EmailTemplate(
            "password_change_otp",
            "Confirm your password change",
            "Use this code to authorize a change to your password.",
            required_variables=OTP_FIELDS,
        ),
        EmailTemplate(
            "employee_invitation_otp",
            "Your invitation code",
            "Use this code to accept your employee invitation.",
            required_variables=OTP_FIELDS,
        ),
        EmailTemplate(
            "two_factor_otp",
            "Your two-factor code",
            "Use this code to complete two-factor authentication.",
            required_variables=OTP_FIELDS,
        ),
        EmailTemplate(
            "password_reset_otp",
            "Your password reset code",
            "Use this code to confirm your password reset.",
            required_variables=OTP_FIELDS,
        ),
        EmailTemplate(
            "user_invitation",
            "You have been invited",
            "An invitation is ready for you.",
            "Accept invitation",
            ("action_url",),
        ),
        EmailTemplate(
            "welcome", "Welcome to LogsBee", "Your LogsBee account is ready.", "Open LogsBee"
        ),
        EmailTemplate(
            "password_changed",
            "Your password was changed",
            "The password for your LogsBee account was changed.",
        ),
        EmailTemplate(
            "suspicious_login",
            "Review a sign-in on your account",
            "We detected a sign-in that needs your attention.",
            "Review activity",
        ),
        EmailTemplate(
            "security_alert",
            "Security alert",
            "There is a security update for your LogsBee account.",
            "Review account",
            ("details",),
        ),
        EmailTemplate(
            "account_deletion",
            "Account deletion update",
            "There is an update about your account deletion.",
            required_variables=("details",),
        ),
        EmailTemplate(
            "organization_notification",
            "Organization update",
            "There is an update from your organization.",
            "View organization",
            ("details",),
        ),
        EmailTemplate(
            "registration_expiration_reminder",
            "Complete your organization registration",
            "Verify the administrator email address to complete your registration.",
            "Resume registration",
            ("details", "action_url"),
        ),
    ),
    EmailProduct.DOCSBEE: (
        EmailTemplate(
            "document_sharing",
            "A document was shared with you",
            "A document is available for you to review.",
            "Open document",
            ("action_url",),
        ),
        EmailTemplate(
            "document_edit_request",
            "Document edit request",
            "Someone has requested an edit to a document.",
            "Review request",
            ("action_url",),
        ),
        EmailTemplate(
            "edit_request_approved",
            "Edit request approved",
            "Your request to edit a document was approved.",
            "Open document",
        ),
        EmailTemplate(
            "edit_request_rejected",
            "Edit request declined",
            "Your request to edit a document was declined.",
            "Review request",
        ),
        EmailTemplate(
            "payment_reminder",
            "Payment reminder",
            "A payment is due.",
            "View payment details",
            ("details",),
        ),
        EmailTemplate(
            "payment_confirmation",
            "Payment confirmed",
            "We received your payment.",
            "View payment details",
        ),
        EmailTemplate(
            "payment_receipt",
            "Payment receipt",
            "Your payment acknowledgement is attached. It serves no tax-invoice purpose.",
            required_variables=("receipt_number",),
        ),
        EmailTemplate(
            "document_retention_warning",
            "Document retention reminder",
            "A document is approaching the end of its retention period.",
            "Review document",
            ("details",),
        ),
        EmailTemplate(
            "document_expiration",
            "Document expiration notice",
            "A document has expired.",
            "View details",
            ("details",),
        ),
        EmailTemplate(
            "case_hearing_reminder",
            "Upcoming hearing",
            "A hearing is coming up.",
            "View case",
            ("details",),
        ),
        EmailTemplate(
            "google_drive_backup_failure",
            "Google Drive backup failed",
            "DocsBee could not complete a Google Drive backup.",
            "Review backup settings",
            ("details",),
        ),
        EmailTemplate(
            "client_communication",
            "A message from your team",
            "Your team has sent you a message.",
            "Open DocsBee",
            ("details",),
        ),
    ),
}


def validate_secure_url(value: str) -> None:
    try:
        parts = urlsplit(value)
        valid = (
            parts.scheme == "https" and parts.hostname and not parts.username and not parts.password
        )
    except ValueError:
        valid = False
    if not valid or any(character.isspace() or ord(character) < 32 for character in value):
        raise ValueError("An absolute HTTPS URL without embedded credentials is required")


def get_template(
    product: EmailProduct,
    name: str,
    version: int = 1,
    language: TemplateLanguage = TemplateLanguage.ENGLISH,
) -> EmailTemplate:
    for template in TEMPLATES[product]:
        if (template.name, template.version, template.language) == (name, version, language):
            return template
    raise LookupError("Email template was not found")


@lru_cache(maxsize=1)
def template_environment() -> Environment:
    return Environment(
        loader=FileSystemLoader(Path(__file__).resolve().parents[1] / "templates"),
        autoescape=select_autoescape(("html",)),
        undefined=StrictUndefined,
        auto_reload=False,
        trim_blocks=True,
        lstrip_blocks=True,
    )


def get_template_branding(product: EmailProduct, settings: Settings) -> TemplateBranding:
    if product is EmailProduct.LOGSBEE:
        return TemplateBranding(
            name=settings.logsbee_brand_name,
            color=settings.logsbee_brand_color,
            logo_url=settings.logsbee_brand_logo_url or None,
        )
    return TemplateBranding(
        name=settings.docsbee_brand_name,
        color=settings.docsbee_brand_color,
        logo_url=settings.docsbee_brand_logo_url or None,
    )


def render_template(
    template: EmailTemplate,
    variables: TemplateVariables,
    branding: TemplateBranding,
) -> RenderedEmail:
    if any(getattr(variables, field) is None for field in template.required_variables):
        raise ValueError("One or more required email template variables are missing")
    if not template.is_otp and (
        variables.code is not None or variables.expires_in_minutes is not None
    ):
        raise ValueError("This email template does not accept verification codes")
    if template.action_label is None and variables.action_url is not None:
        raise ValueError("This email template does not accept an action URL")
    if variables.receipt_number is not None and template.name != "payment_receipt":
        raise ValueError("This email template does not accept a receipt number")
    subject = (
        f"{template.subject} {variables.receipt_number}"
        if template.name == "payment_receipt"
        else template.subject
    )
    environment = template_environment()
    context = {
        "template": template,
        "subject": subject,
        "variables": variables,
        "branding": branding,
    }
    return RenderedEmail(
        subject=subject,
        html_body=environment.get_template("shared/email.html").render(context),
        text_body=environment.get_template("shared/email.txt").render(context).strip(),
    )
