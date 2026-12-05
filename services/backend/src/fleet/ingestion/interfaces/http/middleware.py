"""Request context and response hardening (controls B5, B6).

It sits outermost, so even the generic 500 produced by Starlette carries the same headers
and the same `request_id` as every other response.
"""

import re
import uuid

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from fleet.shared.logging import bind_request_id
from fleet.shared.tracing import TRACEPARENT_HEADER, bind_traceparent

REQUEST_ID_HEADER = "X-Request-ID"
# Accept only short, log-safe ids; anything else is replaced to prevent log injection.
_SAFE_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


def _header(scope: Scope, name: str) -> str | None:
    wanted = name.lower().encode()
    for key, value in scope["headers"]:
        if key == wanted:
            decoded: str = value.decode("latin-1")
            return decoded
    return None


def _request_id_from(scope: Scope) -> str:
    candidate = _header(scope, REQUEST_ID_HEADER)
    if candidate is not None and _SAFE_REQUEST_ID.fullmatch(candidate):
        return candidate
    return str(uuid.uuid4())


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        request_id = _request_id_from(scope)
        bind_request_id(request_id)
        bind_traceparent(_header(scope, TRACEPARENT_HEADER))

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers[REQUEST_ID_HEADER] = request_id
                for name, value in SECURITY_HEADERS.items():
                    headers[name] = value
            await send(message)

        try:
            await self._app(scope, receive, send_with_headers)
        finally:
            bind_request_id(None)
            bind_traceparent(None)
