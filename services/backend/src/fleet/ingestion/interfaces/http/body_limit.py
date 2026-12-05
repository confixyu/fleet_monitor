"""ASGI middleware that bounds the request body while the application reads it (control B4).

It is lazy: it wraps `receive`, so nothing is read, decompressed or checked until the route
asks for the body, which in the ingestion service happens only after the device authenticated
(control B1). Without a bearer token the request is answered `401` before any byte is read.

It never trusts `Content-Length`: bytes are counted as they arrive and, for gzip, again after
incremental decompression, so a gzip bomb is cut at the limit without being inflated in memory.
The body is handed to the route chunk by chunk, already decompressed. The whole read has a
deadline, so a client that trickles bytes cannot hold the connection (slow loris).
"""

import asyncio
import logging
import zlib
from collections.abc import Mapping

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from fleet.ingestion.interfaces.http.dependencies import bearer_token_from
from fleet.ingestion.interfaces.http.errors import ProblemError
from fleet.ingestion.interfaces.http.problem import (
    BAD_REQUEST,
    PAYLOAD_TOO_LARGE,
    REQUEST_TIMEOUT,
    UNAUTHORIZED,
    UNSUPPORTED_MEDIA_TYPE,
)
from fleet.shared.logging import current_request_id, log_event
from fleet.shared.problem import PROBLEM_CONTENT_TYPE, Problem

logger = logging.getLogger(__name__)

# 10 s: 1 MB (the body limit) at the 100 KB/s of a poor mobile link. A typical batch is a few KB.
DEFAULT_BODY_READ_TIMEOUT_S = 10.0
_BODY_METHODS = frozenset({"POST", "PUT", "PATCH"})
_JSON = "application/json"
_GZIP = "gzip"
_GZIP_WBITS = zlib.MAX_WBITS | 16  # gzip container, not raw zlib
_UNAUTHORIZED_HEADERS = {"WWW-Authenticate": "Bearer"}


def _headers(scope: Scope) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}


def _encoding(headers: Mapping[str, str]) -> str:
    return headers.get("content-encoding", "identity").strip().lower()


def _check_media(headers: Mapping[str, str]) -> bool:
    """Return True when the body is gzip-encoded; raise `ProblemError` on unsupported formats."""
    media_type = headers.get("content-type", "").split(";")[0].strip().lower()
    if media_type != _JSON:
        raise ProblemError(UNSUPPORTED_MEDIA_TYPE)
    encoding = _encoding(headers)
    if encoding not in {"identity", _GZIP}:
        raise ProblemError(UNSUPPORTED_MEDIA_TYPE)
    return encoding == _GZIP


class _Inflater:
    """Incremental gzip decompression with a hard cap on the output."""

    def __init__(self, max_bytes: int) -> None:
        self._max = max_bytes
        self._decoder = zlib.decompressobj(_GZIP_WBITS)
        self._produced = 0

    def feed(self, chunk: bytes) -> bytes:
        if self._decoder.eof and chunk:  # bytes after the end of the gzip member
            raise ProblemError(BAD_REQUEST)
        out: list[bytes] = []
        pending = chunk
        try:
            while pending:
                room = self._max - self._produced
                # Ask for one byte more than the room left so overflow is detectable.
                piece = self._decoder.decompress(pending, room + 1)
                self._produced += len(piece)
                if self._produced > self._max:
                    raise ProblemError(PAYLOAD_TOO_LARGE)
                out.append(piece)
                pending = self._decoder.unconsumed_tail
                if self._decoder.eof:
                    break
        except zlib.error:
            raise ProblemError(BAD_REQUEST) from None
        if self._decoder.eof and self._decoder.unused_data:
            raise ProblemError(BAD_REQUEST)
        return b"".join(out)

    def finish(self) -> None:
        if not self._decoder.eof:
            raise ProblemError(BAD_REQUEST)


class _GuardedReceive:
    """Replacement for `receive`: validates, counts, inflates and times the body as it is read."""

    def __init__(
        self, receive: Receive, headers: Mapping[str, str], max_bytes: int, timeout_s: float
    ) -> None:
        self._receive = receive
        self._headers = headers
        self._max = max_bytes
        self._timeout_s = timeout_s
        self._inflater: _Inflater | None = None
        self._deadline: float | None = None
        self._received = 0
        self._complete = False

    async def __call__(self) -> Message:
        if self._complete:
            return await self._receive()  # later calls surface the client disconnect
        if self._deadline is None:
            self._start()
        message = await self._next()
        if message["type"] != "http.request":
            return message
        return self._account(message)

    def _start(self) -> None:
        gzipped = _check_media(self._headers)
        declared = self._headers.get("content-length", "")
        # Fast path only: the real limit is enforced on the bytes actually read.
        if declared.isdigit() and int(declared) > self._max:
            raise ProblemError(PAYLOAD_TOO_LARGE)
        self._inflater = _Inflater(self._max) if gzipped else None
        self._deadline = asyncio.get_running_loop().time() + self._timeout_s

    async def _next(self) -> Message:
        assert self._deadline is not None  # noqa: S101 - set by `_start` before the first read
        try:
            async with asyncio.timeout_at(self._deadline):
                return await self._receive()
        except TimeoutError:
            raise ProblemError(REQUEST_TIMEOUT) from None

    def _account(self, message: Message) -> Message:
        chunk: bytes = message.get("body", b"")
        more = bool(message.get("more_body", False))
        self._received += len(chunk)
        if self._received > self._max:
            raise ProblemError(PAYLOAD_TOO_LARGE)
        if self._inflater is not None:
            chunk = self._inflater.feed(chunk)
            if not more:
                self._inflater.finish()
        self._complete = not more
        return {"type": "http.request", "body": chunk, "more_body": more}


class BodyLimitMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        max_bytes: int,
        read_timeout_s: float = DEFAULT_BODY_READ_TIMEOUT_S,
        require_bearer: bool = False,
    ) -> None:
        self._app = app
        self._max = max_bytes
        self._read_timeout_s = read_timeout_s
        self._require_bearer = require_bearer

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in _BODY_METHODS:
            await self._app(scope, receive, send)
            return
        headers = _headers(scope)
        if self._require_bearer and bearer_token_from(headers.get("authorization", "")) is None:
            log_event(logger, "auth_failed", level=logging.WARNING, reason="missing_bearer_token")
            await self._reject(send, UNAUTHORIZED, _UNAUTHORIZED_HEADERS)
            return
        guarded = _GuardedReceive(receive, headers, self._max, self._read_timeout_s)
        started = False

        async def tracking_send(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self._app(_with_plain_body_headers(scope, headers), guarded, tracking_send)
        except ProblemError as rejected:
            # A framework app turns this into a response itself; a bare ASGI app lets it out here.
            if started:
                raise
            await self._reject(send, rejected.problem)

    @staticmethod
    async def _reject(
        send: Send, problem: Problem, headers: Mapping[str, str] | None = None
    ) -> None:
        payload = problem.body(current_request_id())
        extra = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
        await send(
            {
                "type": "http.response.start",
                "status": problem.status,
                "headers": [
                    (b"content-type", PROBLEM_CONTENT_TYPE.encode()),
                    (b"content-length", str(len(payload)).encode()),
                    *extra,
                ],
            }
        )
        await send({"type": "http.response.body", "body": payload})


def _with_plain_body_headers(scope: Scope, headers: Mapping[str, str]) -> Scope:
    """Describe the body the route will see: decompressed, so no encoding and no stale length."""
    if _encoding(headers) != _GZIP:
        return scope
    kept = [
        (k, v)
        for k, v in scope["headers"]
        if k.lower() not in {b"content-encoding", b"content-length"}
    ]
    return {**scope, "headers": kept}
