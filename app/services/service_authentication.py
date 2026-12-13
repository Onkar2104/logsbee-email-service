"""RS256 service-token verification and authorization."""

from dataclasses import dataclass
from functools import lru_cache
from typing import Any
from uuid import UUID

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from jwt import InvalidTokenError


@dataclass(frozen=True)
class ServiceIdentity:
    """Validated identity and scopes from a calling service token."""

    service_name: str
    product: str
    permissions: frozenset[str]
    subject: str
    key_id: str
    client_id: UUID | None = None


@dataclass(frozen=True)
class ServiceCredential:
    """Public verification data loaded from the local database/cache."""

    service_name: str
    issuer: str
    audience: str
    key_id: str
    public_key_pem: str
    authorized_products: frozenset[str]
    authorized_permissions: frozenset[str]
    is_active: bool
    is_key_active: bool


@lru_cache(maxsize=256)
def load_service_verification_key(public_key_pem: str) -> RSAPublicKey:
    """Cache parsed keys by PEM while active and revoked flags stay database-backed."""
    if not 0 < len(public_key_pem) <= 16_384:
        raise ValueError("Invalid public key")
    key = load_pem_public_key(public_key_pem.encode())
    if not isinstance(key, RSAPublicKey) or key.key_size < 2048:
        raise ValueError("Service verification requires an RSA public key of at least 2048 bits")
    return key


def verify_service_token(
    token: str,
    credential: ServiceCredential,
    *,
    clock_tolerance_seconds: int = 30,
    maximum_lifetime_seconds: int = 300,
) -> ServiceIdentity:
    """Verify signature and required claims, then enforce configured service scopes."""
    if not credential.is_active or not credential.is_key_active:
        raise PermissionError("Service credential is inactive")
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256" or header.get("kid") != credential.key_id:
            raise InvalidTokenError("Unexpected token algorithm or key identifier")
        claims: dict[str, Any] = jwt.decode(
            token,
            load_service_verification_key(credential.public_key_pem),
            algorithms=["RS256"],
            issuer=credential.issuer,
            audience=credential.audience,
            leeway=clock_tolerance_seconds,
            options={"require": ["iss", "aud", "sub", "exp", "iat"]},
        )
        issued_at = claims["iat"]
        expires_at = claims["exp"]
        not_before = claims.get("nbf", issued_at)
        if (
            type(issued_at) is not int
            or type(expires_at) is not int
            or type(not_before) is not int
            or not_before >= expires_at
            or not 0 < expires_at - issued_at <= maximum_lifetime_seconds
        ):
            raise InvalidTokenError("Invalid token lifetime")
    except (InvalidTokenError, OverflowError, TypeError, ValueError) as error:
        raise PermissionError("Service token is invalid or expired") from error

    product = claims.get("product")
    permissions_claim = claims.get("permissions", [])
    subject = claims.get("sub")
    if not isinstance(product, str) or product not in credential.authorized_products:
        raise PermissionError("Service is not authorized for this product")
    if not isinstance(permissions_claim, list) or not all(
        isinstance(permission, str) for permission in permissions_claim
    ):
        raise PermissionError("Service token permissions are invalid")
    permissions = frozenset(permissions_claim)
    if not permissions.issubset(credential.authorized_permissions):
        raise PermissionError("Service token includes unauthorized permissions")
    if not isinstance(subject, str) or not subject:
        raise PermissionError("Service token subject is missing")
    return ServiceIdentity(
        service_name=credential.service_name,
        product=product,
        permissions=permissions,
        subject=subject,
        key_id=credential.key_id,
    )
