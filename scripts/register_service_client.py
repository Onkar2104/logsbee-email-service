"""Register a service client and create an RSA key pair for local development."""

import argparse
import asyncio
import os
from pathlib import Path
from uuid import uuid4

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import select

from app.core.event_loop import create_event_loop
from app.database.session import session_factory
from app.models.service_client import ServiceClient
from app.models.service_public_key import ServicePublicKey


async def register_service_client(
    service_name: str,
    issuer: str,
    audience: str,
    products: list[str],
    permissions: list[str],
    private_key_path: Path,
) -> str:
    """Persist a service and its public key, writing the private key locally."""
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    private_bytes = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public_bytes = private_key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    private_key_path.parent.mkdir(parents=True, exist_ok=True)
    if private_key_path.suffix.lower() not in {".pem", ".key"}:
        raise ValueError("Private key path must have a .pem or .key suffix")
    descriptor = os.open(private_key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as destination:
        destination.write(private_bytes)
    key_id = f"{service_name}-{uuid4().hex}"

    async with session_factory.begin() as session:
        result = await session.execute(
            select(ServiceClient).where(ServiceClient.service_name == service_name)
        )
        client = result.scalar_one_or_none()
        if client is None:
            client = ServiceClient(
                service_name=service_name,
                token_issuer=issuer,
                token_audience=audience,
                authorized_products=products,
                authorized_permissions=permissions,
            )
            session.add(client)
            await session.flush()
        elif client.token_issuer != issuer or client.token_audience != audience:
            raise ValueError(
                "Existing service issuer and audience do not match the supplied values"
            )
        else:
            client.authorized_products = products
            client.authorized_permissions = permissions
        session.add(
            ServicePublicKey(
                service_client_id=client.id,
                key_id=key_id,
                public_key_pem=public_bytes.decode("utf-8"),
                is_active=True,
            )
        )
    return key_id


def create_argument_parser() -> argparse.ArgumentParser:
    """Build the registration command argument parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service-name", required=True)
    parser.add_argument("--issuer", required=True)
    parser.add_argument("--audience", default="logsbee-email-service")
    parser.add_argument("--product", action="append", required=True)
    parser.add_argument("--permission", action="append", required=True)
    parser.add_argument("--private-key-path", type=Path, required=True)
    return parser


async def main() -> None:
    """Run the local service registration command."""
    arguments = create_argument_parser().parse_args()
    key_id = await register_service_client(
        arguments.service_name,
        arguments.issuer,
        arguments.audience,
        arguments.product,
        arguments.permission,
        arguments.private_key_path,
    )
    print(f"Service registered. Key ID: {key_id}")
    print(f"Private key saved to: {arguments.private_key_path}")


if __name__ == "__main__":
    asyncio.run(main(), loop_factory=create_event_loop)

