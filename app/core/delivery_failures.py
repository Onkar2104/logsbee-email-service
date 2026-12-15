"""Payload-free failure metadata shared by delivery, persistence, and status reads."""

from dataclasses import dataclass
from enum import StrEnum


class ProviderFailureKind(StrEnum):
    """Existing retry and failover decisions, independent of the diagnostic code."""

    PERMANENT = "permanent"
    RETRYABLE = "retryable"
    AMBIGUOUS = "ambiguous"
    EXPIRED = "expired"


class EmailFailureCode(StrEnum):
    RECIPIENT_DOMAIN_BLOCKED = "recipient_domain_blocked"
    RECIPIENT_SUPPRESSED = "recipient_suppressed"
    TEMPLATE_RENDERING_FAILED = "template_rendering_failed"
    PROVIDER_AUTHENTICATION_FAILED = "provider_authentication_failed"
    PROVIDER_HTTP_ERROR = "provider_http_error"
    PROVIDER_RATE_LIMITED = "provider_rate_limited"
    PROVIDER_NETWORK_ERROR = "provider_network_error"
    PROVIDER_TIMEOUT = "provider_timeout"
    PROVIDER_RESPONSE_INVALID = "provider_response_invalid"
    PROVIDER_SMTP_ERROR = "provider_smtp_error"
    PROVIDER_RECIPIENT_REJECTED = "provider_recipient_rejected"
    PROVIDER_REPORTED_FAILURE = "provider_reported_failure"
    PROVIDER_DELIVERY_FAILED = "provider_delivery_failed"
    DELIVERY_OUTCOME_UNKNOWN = "delivery_outcome_unknown"
    ATTEMPT_LEASE_EXPIRED = "attempt_lease_expired"
    EMAIL_EXPIRED = "email_expired"
    QUEUE_PAYLOAD_MISSING = "queue_payload_missing"
    QUEUE_PAYLOAD_UNREADABLE = "queue_payload_unreadable"
    QUEUE_DATABASE_ERROR = "queue_database_error"

    @property
    def detail(self) -> str:
        return FAILURE_DETAILS[self]


FAILURE_DETAILS = {
    EmailFailureCode.RECIPIENT_DOMAIN_BLOCKED: (
        "Recipient domain is excluded by the worker's recipient allowlist."
    ),
    EmailFailureCode.RECIPIENT_SUPPRESSED: "A recipient is suppressed for this product.",
    EmailFailureCode.TEMPLATE_RENDERING_FAILED: "The email template could not be rendered.",
    EmailFailureCode.PROVIDER_AUTHENTICATION_FAILED: (
        "The provider refused authentication or authorization."
    ),
    EmailFailureCode.PROVIDER_HTTP_ERROR: "The provider returned an unsuccessful HTTP response.",
    EmailFailureCode.PROVIDER_RATE_LIMITED: "The provider returned a rate-limit response.",
    EmailFailureCode.PROVIDER_NETWORK_ERROR: "The provider connection failed or was interrupted.",
    EmailFailureCode.PROVIDER_TIMEOUT: "The provider operation timed out.",
    EmailFailureCode.PROVIDER_RESPONSE_INVALID: "The provider's acceptance could not be verified.",
    EmailFailureCode.PROVIDER_SMTP_ERROR: "The SMTP server rejected a delivery operation.",
    EmailFailureCode.PROVIDER_RECIPIENT_REJECTED: "The SMTP server rejected the recipients.",
    EmailFailureCode.PROVIDER_REPORTED_FAILURE: "The provider reported a delivery failure.",
    EmailFailureCode.PROVIDER_DELIVERY_FAILED: "The provider attempt failed.",
    EmailFailureCode.DELIVERY_OUTCOME_UNKNOWN: "Provider acceptance could not be determined.",
    EmailFailureCode.ATTEMPT_LEASE_EXPIRED: "The lease expired during an unfinished attempt.",
    EmailFailureCode.EMAIL_EXPIRED: "The email's delivery window has closed.",
    EmailFailureCode.QUEUE_PAYLOAD_MISSING: "The queued email has no payload.",
    EmailFailureCode.QUEUE_PAYLOAD_UNREADABLE: "The queued email payload could not be decoded.",
    EmailFailureCode.QUEUE_DATABASE_ERROR: "A worker queue database operation failed.",
}


# Treat even structured provider fields as untrusted. Only known protocol codes survive.
PROVIDER_ERROR_CODES = frozenset(
    {
        "mj-0001",
        "mj-0002",
        "mj-0003",
        "mj-0004",
        "mj-0005",
        "mj-0006",
        "mj-0007",
        "mj-0008",
        "mj-0011",
        "mj-0012",
        "mj-0013",
        "mj-0015",
        "send-0003",
        "send-0004",
        "send-0006",
        "send-0007",
        "send-0008",
        "send-0010",
        "send-0011",
        "send-0012",
        "send-0015",
        "send-0016",
        "invalid_parameter",
        "missing_parameter",
        "out_of_range",
        "unauthorized",
        "document_not_found",
        "method_not_allowed",
        "not_enough_credits",
        "duplicate_parameter",
        "duplicate_request",
        "account_under_validation",
        "permission_denied",
        "invalid_idempotency_key",
        "validation_error",
        "missing_api_key",
        "restricted_api_key",
        "invalid_api_key",
        "suspended_api_key",
        "invalid_permission",
        "email_above_quota",
        "rate_limit_exceeded",
        "daily_quota_exceeded",
        "monthly_quota_exceeded",
        "not_found",
        "invalid_idempotent_request",
        "concurrent_idempotent_requests",
        "application_error",
        "internal_server_error",
    }
)


def safe_provider_code(value: object) -> str | None:
    if (
        isinstance(value, str)
        and len(value) <= 40
        and (
            value in PROVIDER_ERROR_CODES
            or (len(value) == 3 and value[0] in "45" and value.isascii() and value.isdigit())
        )
    ):
        return value
    return None


@dataclass(frozen=True)
class DeliveryFailure:
    kind: ProviderFailureKind
    code: EmailFailureCode
    http_status: int | None = None
    provider_code: str | None = None

    def __post_init__(self) -> None:
        if self.http_status is not None and (
            type(self.http_status) is not int or not 100 <= self.http_status <= 599
        ):
            object.__setattr__(self, "http_status", None)
        object.__setattr__(self, "provider_code", safe_provider_code(self.provider_code))

    @classmethod
    def from_kind(cls, kind: ProviderFailureKind) -> "DeliveryFailure":
        code = {
            ProviderFailureKind.AMBIGUOUS: EmailFailureCode.DELIVERY_OUTCOME_UNKNOWN,
            ProviderFailureKind.EXPIRED: EmailFailureCode.EMAIL_EXPIRED,
        }.get(kind, EmailFailureCode.PROVIDER_DELIVERY_FAILED)
        return cls(kind, code)
