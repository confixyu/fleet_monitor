"""Runs the ASGI lifespan of an application by hand (httpx's transport does not)."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from starlette.types import ASGIApp, Message

LIFESPAN_TIMEOUT_S = 60.0


@asynccontextmanager
async def running(app: ASGIApp) -> AsyncIterator[None]:
    """Startup before the block, shutdown after it; an error of either is raised."""
    to_app: asyncio.Queue[Message] = asyncio.Queue()
    from_app: asyncio.Queue[Message] = asyncio.Queue()

    async def receive() -> Message:
        return await to_app.get()

    async def send(message: Message) -> None:
        await from_app.put(message)

    task = asyncio.create_task(app({"type": "lifespan", "asgi": {"version": "3.0"}}, receive, send))
    await to_app.put({"type": "lifespan.startup"})
    async with asyncio.timeout(LIFESPAN_TIMEOUT_S):
        started = await from_app.get()
    if started["type"] != "lifespan.startup.complete":
        raise RuntimeError(f"startup failed: {started.get('message')}")
    try:
        yield
    finally:
        await to_app.put({"type": "lifespan.shutdown"})
        async with asyncio.timeout(LIFESPAN_TIMEOUT_S):
            stopped = await from_app.get()
        await task
        if stopped["type"] != "lifespan.shutdown.complete":
            raise RuntimeError(f"shutdown failed: {stopped.get('message')}")
