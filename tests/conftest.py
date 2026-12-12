"""Isolate application configuration from development and production during pytest."""

import asyncio
import os
from collections.abc import Callable

import pytest

from app.core.event_loop import create_event_loop

os.environ["APP_ENVIRONMENT"] = "test"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--require-postgres", action="store_true", help="Fail if PostgreSQL is absent")


def pytest_asyncio_loop_factories() -> dict[str, Callable[[], asyncio.AbstractEventLoop]]:
    return {"selector": create_event_loop}
