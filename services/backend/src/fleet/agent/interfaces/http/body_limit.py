"""ASGI middleware that bounds the request body while the application reads it (SECURITY.md).

Bytes are counted as they arrive, never trusting `Content-Length` (which only gives a fast
rejection). The only body this service reads is a question of at most 1.000 characters, so there
is no decompression: a `Content-Encoding` is not honoured by the JSON parser and fails as invalid.
"""

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from fleet.agent.interfaces.http.errors import ProblemError
from fleet.agent.interfaces.http.problems import PAYLOAD_TOO_LARGE

_BODY_METHODS = frozenset({"POST", "PUT", "PATCH"})


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self._app = app
        self._max = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in _BODY_METHODS:
            await self._app(scope, receive, send)
            return
        declared = dict(scope["headers"]).get(b"content-length", b"")
        too_large_declared = declared.isdigit() and int(declared) > self._max
        received = 0

        async def counting_receive() -> Message:
            nonlocal received
            if too_large_declared:
                raise ProblemError(PAYLOAD_TOO_LARGE)
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self._max:
                    raise ProblemError(PAYLOAD_TOO_LARGE)
            return message

        await self._app(scope, counting_receive, send)
