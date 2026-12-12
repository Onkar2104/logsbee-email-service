"""Isolate application configuration from development and production during pytest."""

import asyncio
import os
import sys

import pytest

os.environ["APP_ENVIRONMENT"] = "test"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--require-postgres", action="store_true", help="Fail if PostgreSQL is absent")


@pytest.fixture(scope="session")
def event_loop_policy() -> asyncio.AbstractEventLoopPolicy:
    if sys.platform == "win32":
        return asyncio.WindowsSelectorEventLoopPolicy()
    return asyncio.DefaultEventLoopPolicy()
