"""Resolve local development and test targets without exposing credentials."""

from os import environ
from typing import Literal

from dotenv import dotenv_values
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

LocalEnvironment = Literal["development", "test"]
LOCAL_DATABASE_NAMES: dict[LocalEnvironment, str] = {
    "development": "logsbee_email",
    "test": "logsbee_email_test",
}


def load_local_database_url(environment: LocalEnvironment, *, required: bool = True) -> URL | None:
    if environment == "test":
        variable = "TEST_DATABASE_URL"
        file_values = {
            **dotenv_values("env/.env", interpolate=False, encoding="utf-8-sig"),
            **dotenv_values("env/.env.test", interpolate=False, encoding="utf-8-sig"),
        }
    else:
        variable = "DATABASE_URL"
        file_values = {
            **dotenv_values(".env", interpolate=False, encoding="utf-8-sig"),
            **dotenv_values("env/.env.development", interpolate=False, encoding="utf-8-sig"),
        }
    value = environ.get(variable, file_values.get(variable))
    if not value:
        if required:
            raise ValueError(f"Configure {variable} for the {environment} database")
        return None
    database_name = LOCAL_DATABASE_NAMES[environment]
    try:
        url = make_url(value)
    except (ValueError, ArgumentError):
        raise ValueError(f"{variable} must be a valid PostgreSQL URL") from None
    if (
        url.drivername != "postgresql+psycopg"
        or url.host not in {"127.0.0.1", "localhost", "::1"}
        or url.database != database_name
        or url.query
    ):
        raise ValueError(f"{variable} must target local {database_name} using postgresql+psycopg")
    return url
