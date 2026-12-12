"""FastAPI dependencies for service-to-service authentication."""

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.observability import STAGE_DURATION
from app.core.settings import get_settings
from app.database.session import get_database_session
from app.models.service_client import ServiceClient, ServiceRequestLimit
from app.models.service_public_key import ServicePublicKey
from app.services.service_authentication import (
    ServiceCredential,
    ServiceIdentity,
    verify_service_token,
)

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
        select(ServiceClient, ServicePublicKey)
        .join(ServicePublicKey, ServicePublicKey.service_client_id == ServiceClient.id)
        .where(ServicePublicKey.key_id == key_id)
    )
    with STAGE_DURATION.labels("service_lookup").time():
        result = await database_session.execute(query)
    client_and_key = result.first()
    if client_and_key is None:
        raise HTTPException(status_code=401, detail="Service token key is not registered")

    service_client, public_key = client_and_key
    credential = ServiceCredential(
        service_name=service_client.service_name,
        issuer=service_client.token_issuer,
        audience=service_client.token_audience,
        key_id=public_key.key_id,
        public_key_pem=public_key.public_key_pem,
        authorized_products=frozenset(service_client.authorized_products),
        authorized_permissions=frozenset(service_client.authorized_permissions),
        is_active=service_client.is_active,
        is_key_active=public_key.is_active and public_key.revoked_at is None,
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
    client_id = service_client.id
    await consume_request_allowance(database_session, client_id)
    return replace(identity, client_id=client_id)


async def consume_request_allowance(database_session: AsyncSession, client_id: UUID) -> None:
    now = datetime.now(UTC)
    minute = now.replace(second=0, microsecond=0)
    maximum = get_settings().service_request_limit_per_minute
    counter = ServiceRequestLimit
    statement = (
        insert(counter)
        .values(service_client_id=client_id, minute=minute, request_count=1)
        .on_conflict_do_update(
            index_elements=[counter.service_client_id, counter.minute],
            set_={"request_count": counter.request_count + 1},
            where=counter.request_count < maximum,
        )
        .returning(counter.request_count)
    )
    with STAGE_DURATION.labels("service_rate_limit_update").time():
        allowed = await database_session.scalar(statement)
    with STAGE_DURATION.labels("service_rate_limit_commit").time():
        await database_session.commit()
    if allowed is None:
        raise HTTPException(
            status_code=429,
            detail="Service request rate limit reached",
            headers={"Retry-After": str(60 - now.second)},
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
