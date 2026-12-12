"""Event loop compatible with Psycopg on Windows and Unix."""

import asyncio


def create_event_loop(*, use_subprocess: bool = False) -> asyncio.AbstractEventLoop:
    return asyncio.SelectorEventLoop()
