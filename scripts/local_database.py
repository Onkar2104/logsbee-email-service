"""Verify or migrate one explicitly selected LogsBee database on localhost."""

import argparse

from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from alembic import command
from app.database.local_database import (
    LOCAL_DATABASE_NAMES,
    LocalEnvironment,
    load_local_database_url,
)


def run_local_database_command(environment: LocalEnvironment, *, upgrade: bool) -> str | None:
    url = load_local_database_url(environment)
    assert url is not None
    engine = create_engine(url, connect_args={"connect_timeout": 5}, hide_parameters=True)
    try:
        with engine.begin() as connection:
            actual_database = connection.scalar(text("SELECT current_database()"))
            if actual_database != LOCAL_DATABASE_NAMES[environment]:
                raise ValueError("PostgreSQL reported an unexpected database name")
            if upgrade:
                config = Config("alembic.ini")
                config.attributes["connection"] = connection
                command.upgrade(config, "head")
            table = connection.scalar(text("SELECT to_regclass('alembic_version')"))
            if table is not None:
                revision: str | None = connection.scalar(
                    text("SELECT version_num FROM alembic_version")
                )
                return revision
            return None
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("environment", choices=LOCAL_DATABASE_NAMES)
    parser.add_argument("action", choices=("check", "upgrade"))
    arguments = parser.parse_args()
    try:
        revision = run_local_database_command(
            arguments.environment, upgrade=arguments.action == "upgrade"
        )
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    except SQLAlchemyError as error:
        failure = (
            "PostgreSQL rejected the configured credentials"
            if "authentication failed" in str(error)
            else "PostgreSQL connection or migration failed"
        )
        parser.exit(1, f"{failure}. Check the local database configuration and role grants.\n")
    print(
        f"{LOCAL_DATABASE_NAMES[arguments.environment]} connected. Revision: {revision or 'none'}"
    )


if __name__ == "__main__":
    main()
