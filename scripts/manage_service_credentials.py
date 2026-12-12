"""Activate clients, add rotation keys, and revoke credentials through the local database."""

import argparse
import asyncio
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.event_loop import create_event_loop
from app.database.local_database import load_local_database_url
from app.models import ServiceClient, ServicePublicKey
from app.services.service_authentication import load_service_verification_key


async def run(args: argparse.Namespace) -> None:
    url = load_local_database_url("development")
    assert url is not None
    engine = create_async_engine(url, hide_parameters=True, connect_args={"connect_timeout": 5})
    sessions = async_sessionmaker(engine)
    try:
        async with sessions.begin() as session:
            database = await session.scalar(text("SELECT current_database()"))
            if database != "logsbee_email":
                raise ValueError("Unexpected PostgreSQL database")
            client = await session.scalar(
                select(ServiceClient)
                .where(ServiceClient.service_name == args.service)
                .with_for_update()
            )
            if client is None:
                raise ValueError("Service client was not found")
            if args.action in {"activate", "deactivate"}:
                client.is_active = args.action == "activate"
                return
            if args.action == "add-key":
                pem = args.public_key.read_text(encoding="utf-8")
                load_service_verification_key(pem)
                session.add(
                    ServicePublicKey(
                        service_client_id=client.id,
                        key_id=args.key_id,
                        public_key_pem=pem,
                        is_active=True,
                        id=uuid4(),
                    )
                )
                return
            credential = await session.scalar(
                select(ServicePublicKey)
                .where(
                    ServicePublicKey.service_client_id == client.id,
                    ServicePublicKey.key_id == args.key_id,
                )
                .with_for_update()
            )
            if credential is None:
                raise ValueError("Service credential was not found")
            credential.is_active = False
            credential.revoked_at = credential.revoked_at or datetime.now(UTC)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="action", required=True)
    for action in ("activate", "deactivate", "add-key", "revoke-key"):
        command = subcommands.add_parser(action)
        command.add_argument("service")
        if action in {"add-key", "revoke-key"}:
            command.add_argument("key_id")
        if action == "add-key":
            command.add_argument("public_key", type=Path)
    args = parser.parse_args()
    try:
        asyncio.run(run(args), loop_factory=create_event_loop)
    except (OSError, ValueError):
        parser.exit(
            1, "Credential update failed. Check the service, key and database configuration.\n"
        )
    print("Credential update committed")


if __name__ == "__main__":
    main()
