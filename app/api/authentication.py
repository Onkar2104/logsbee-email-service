"""FastAPI dependencies for service-to-service authentication."""

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Annotated, cast
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.observability import STAGE_DURATION
from app.core.settings import get_settings
from app.database.session import get_database_session
from app.models.service_client import ServiceClient
from app.models.service_public_key import ServicePublicKey
from app.services.service_authentication import (
    ServiceCredential,
    ServiceIdentity,
    verify_service_token,
)
from app.services.service_rate_limiter import service_rate_limiter

service_bearer = HTTPBearer(auto_error=False, bearerFormat="JWT")
DatabaseSession = Annotated[AsyncSession, Depends(get_database_session)]
BearerCredentials = Annotated[HTTPAuthorizationCredentials | None, Depends(service_bearer)]


async def authenticate_service(
    credentials: BearerCredentials,
    database_session: DatabaseSession,
) -> ServiceIdentity:
    """Resolve the token key locally and validate the signed service token."""
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Bearer token is required"
        )
    try:
        token_header = jwt.get_unverified_header(credentials.credentials)
        key_id = token_header.get("kid")
        if (
            not isinstance(key_id, str)
            or not 0 < len(key_id) <= 128
            or token_header.get("alg") != "RS256"
        ):
            raise ValueError("Token key identifier is missing")
    except (jwt.InvalidTokenError, ValueError) as error:
        raise HTTPException(status_code=401, detail="Service token is invalid") from error

    query = (
        select(
            ServiceClient.id.label("client_id"),
            ServiceClient.service_name.label("service_name"),
            ServiceClient.token_issuer.label("token_issuer"),
            ServiceClient.token_audience.label("token_audience"),
            ServiceClient.authorized_products.label("authorized_products"),
            ServiceClient.authorized_permissions.label("authorized_permissions"),
            ServiceClient.is_active.label("service_is_active"),
            ServicePublicKey.key_id.label("key_id"),
            ServicePublicKey.public_key_pem.label("public_key_pem"),
            ServicePublicKey.is_active.label("key_is_active"),
            ServicePublicKey.revoked_at.label("key_revoked_at"),
        )
        .join(ServicePublicKey, ServicePublicKey.service_client_id == ServiceClient.id)
        .where(ServicePublicKey.key_id == key_id)
    )
    with STAGE_DURATION.labels("service_lookup").time():
        result = await database_session.execute(query)
    credential_row = result.mappings().first()
    if credential_row is None:
        raise HTTPException(status_code=401, detail="Service token key is not registered")

    credential = ServiceCredential(
        service_name=cast(str, credential_row["service_name"]),
        issuer=cast(str, credential_row["token_issuer"]),
        audience=cast(str, credential_row["token_audience"]),
        key_id=cast(str, credential_row["key_id"]),
        public_key_pem=cast(str, credential_row["public_key_pem"]),
        authorized_products=frozenset(cast(list[str], credential_row["authorized_products"])),
        authorized_permissions=frozenset(
            cast(list[str], credential_row["authorized_permissions"])
        ),
        is_active=cast(bool, credential_row["service_is_active"]),
        is_key_active=cast(bool, credential_row["key_is_active"])
        and credential_row["key_revoked_at"] is None,
    )
    try:
        settings = get_settings()
        with STAGE_DURATION.labels("token_verification").time():
            identity = verify_service_token(
                credentials.credentials,
                credential,
                clock_tolerance_seconds=settings.service_token_clock_tolerance_seconds,
                maximum_lifetime_seconds=settings.service_token_default_lifetime_seconds,
            )
    except PermissionError as error:
        if isinstance(error.__cause__, jwt.ExpiredSignatureError):
            raise HTTPException(status_code=401, detail="Service token has expired") from None
        if error.__cause__ is not None:
            raise HTTPException(status_code=401, detail="Service token is invalid") from None
        raise HTTPException(status_code=403, detail=str(error)) from error
    client_id = cast(UUID, credential_row["client_id"])
    await consume_request_allowance(database_session, client_id)
    return replace(identity, client_id=client_id)


async def consume_request_allowance(database_session: AsyncSession, client_id: UUID) -> None:
    now = datetime.now(UTC)
    await service_rate_limiter.consume(
        database_session,
        client_id,
        maximum_requests=get_settings().service_request_limit_per_minute,
        now=now,
    )


def require_service_permission(permission: str) -> Callable[..., ServiceIdentity]:
    """Create a dependency that requires one verified token permission."""

    def check_permission(
        identity: Annotated[ServiceIdentity, Depends(authenticate_service)],
    ) -> ServiceIdentity:
        if permission not in identity.permissions:
            raise HTTPException(
                status_code=403,
                detail="Service token lacks the required permission",
            )
        return identity

    return check_permission
