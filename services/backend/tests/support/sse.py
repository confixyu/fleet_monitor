"""Drives an ASGI app by hand to read the first chunks of a streaming response."""

import asyncio
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from starlette.types import ASGIApp, Message

READ_TIMEOUT_S = 5.0


@dataclass
class SseEvent:
    event: str
    data: Any
    id: str | None = None


def parse_events(raw: bytes) -> list[SseEvent]:
    events = []
    for block in raw.decode().split("\n\n"):
        if not block.strip() or block.startswith(":"):
            continue
        fields: dict[str, str] = {}
        for line in block.split("\n"):
            name, _, value = line.partition(": ")
            fields[name] = value
        events.append(SseEvent(fields["event"], json.loads(fields["data"]), fields.get("id")))
    return events


@dataclass
class OpenStream:
    """A GET to a streaming route that stays open until `close()`."""

    task: asyncio.Task[None]
    messages: asyncio.Queue[Message]
    disconnect: asyncio.Event
    status: int = 0
    headers: dict[str, str] = field(default_factory=dict)
    _buffer: bytes = b""

    async def next_events(self, count: int) -> list[SseEvent]:
        """Read until `count` complete events arrived."""
        async with asyncio.timeout(READ_TIMEOUT_S):
            while self._buffer.count(b"\n\n") < count:
                message = await self.messages.get()
                if message["type"] == "http.response.start":
                    self.status = message["status"]
                    self.headers = {k.decode().lower(): v.decode() for k, v in message["headers"]}
                elif message["type"] == "http.response.body":
                    self._buffer += message.get("body", b"")
                    if not message.get("more_body", False):
                        break
        events = parse_events(self._buffer)
        self._buffer = b""
        return events

    async def wait_closed(self, timeout_s: float) -> bool:
        """Whether the server ended the response by itself within `timeout_s`."""
        done, _ = await asyncio.wait({self.task}, timeout=timeout_s)
        return bool(done)

    async def close(self) -> None:
        self.disconnect.set()
        await asyncio.wait_for(self.task, READ_TIMEOUT_S)


async def open_stream(
    app: ASGIApp, path: str, headers: Mapping[str, str] | None = None
) -> OpenStream:
    messages: asyncio.Queue[Message] = asyncio.Queue()
    disconnect = asyncio.Event()

    async def receive() -> Message:
        await disconnect.wait()
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        await messages.put(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
        "client": ("127.0.0.1", 50000),
        "server": ("test", 80),
        "scheme": "http",
    }
    task = asyncio.create_task(app(scope, receive, send))
    return OpenStream(task, messages, disconnect)
