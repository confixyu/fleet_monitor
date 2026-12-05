"""BodyLimitMiddleware: size and format abuse cases (control B4)."""

import asyncio
import gzip
import json
import tracemalloc
import zlib
from collections.abc import AsyncIterator

import httpx
import pytest
from starlette.types import Message, Receive, Scope, Send

from fleet.ingestion.interfaces.http.body_limit import BodyLimitMiddleware

MAX_BYTES = 1_048_576
JSON = {"Content-Type": "application/json"}


class Downstream:
    """Reads the whole body and echoes its size; records that it was reached and how it ended."""

    def __init__(self) -> None:
        self.calls = 0
        self.bodies = 0  # requests whose body was read to the end without being rejected
        self.last_headers: dict[str, str] = {}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        self.calls += 1
        self.last_headers = {k.decode(): v.decode() for k, v in scope["headers"]}
        body = b""
        while True:
            message = await receive()
            body += message.get("body", b"")
            if not message.get("more_body", False):
                break
        self.bodies += 1
        payload = json.dumps({"size": len(body)}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send({"type": "http.response.body", "body": payload})


@pytest.fixture
def downstream() -> Downstream:
    return Downstream()


@pytest.fixture
async def client(downstream: Downstream) -> AsyncIterator[httpx.AsyncClient]:
    app = BodyLimitMiddleware(downstream, max_bytes=MAX_BYTES)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


@pytest.mark.unit
async def test_body_within_the_limit_reaches_the_app(
    client: httpx.AsyncClient, downstream: Downstream
) -> None:
    response = await client.post("/x", content=b'{"a": 1}', headers=JSON)

    assert response.status_code == 200
    assert response.json() == {"size": 8}
    assert downstream.calls == 1


@pytest.mark.unit
async def test_two_megabyte_body_is_413(client: httpx.AsyncClient, downstream: Downstream) -> None:
    response = await client.post("/x", content=b"a" * (2 * MAX_BYTES), headers=JSON)

    assert response.status_code == 413
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["status"] == 413
    assert downstream.bodies == 0


@pytest.mark.unit
async def test_streamed_body_without_content_length_is_counted_while_reading(
    downstream: Downstream,
) -> None:
    app = BodyLimitMiddleware(downstream, max_bytes=MAX_BYTES)
    chunks = [b"a" * 400_000] * 3  # 1.2 MB, no Content-Length declared
    sent: list[Message] = []

    async def receive() -> Message:
        chunk = chunks.pop(0)
        return {"type": "http.request", "body": chunk, "more_body": bool(chunks)}

    async def send(message: Message) -> None:
        sent.append(message)

    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": "/x",
        "headers": [(b"content-type", b"application/json")],
    }
    await app(scope, receive, send)

    assert sent[0]["status"] == 413
    assert downstream.bodies == 0


@pytest.mark.unit
async def test_gzip_bomb_is_413_without_exhausting_memory(
    client: httpx.AsyncClient, downstream: Downstream
) -> None:
    compressor = zlib.compressobj(wbits=zlib.MAX_WBITS | 16)
    zeros = bytes(1_048_576)
    bomb = b"".join(compressor.compress(zeros) for _ in range(100)) + compressor.flush()
    assert len(bomb) < 200_000  # ~1 KB-class payload that expands to 100 MB

    tracemalloc.start()
    try:
        response = await client.post(
            "/x", content=bomb, headers={**JSON, "Content-Encoding": "gzip"}
        )
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert response.status_code == 413
    assert downstream.bodies == 0
    assert peak < 10 * MAX_BYTES


@pytest.mark.unit
async def test_valid_gzip_is_decompressed_for_the_app(
    client: httpx.AsyncClient, downstream: Downstream
) -> None:
    raw = json.dumps({"hello": "world"}).encode()

    response = await client.post(
        "/x", content=gzip.compress(raw), headers={**JSON, "Content-Encoding": "gzip"}
    )

    assert response.status_code == 200
    assert response.json() == {"size": len(raw)}
    assert "content-encoding" not in downstream.last_headers
    # The decompressed length is unknown up front, so the stale one is dropped.
    assert "content-length" not in downstream.last_headers


@pytest.mark.unit
@pytest.mark.parametrize(
    "payload",
    [b"this is not gzip", gzip.compress(b'{"a": 1}')[:-6], gzip.compress(b"{}") + b"junk"],
    ids=["not-gzip", "truncated", "trailing-garbage"],
)
async def test_invalid_gzip_is_400(
    client: httpx.AsyncClient, downstream: Downstream, payload: bytes
) -> None:
    response = await client.post(
        "/x", content=payload, headers={**JSON, "Content-Encoding": "gzip"}
    )

    assert response.status_code == 400
    assert downstream.bodies == 0


@pytest.mark.unit
@pytest.mark.parametrize(
    "headers",
    [
        {"Content-Type": "text/plain"},
        {"Content-Type": "application/xml"},
        {"Content-Type": "application/json", "Content-Encoding": "br"},
        {"Content-Type": "application/json", "Content-Encoding": "deflate"},
    ],
    ids=["text", "xml", "brotli", "deflate"],
)
async def test_unsupported_media_type_or_encoding_is_415(
    client: httpx.AsyncClient, downstream: Downstream, headers: dict[str, str]
) -> None:
    response = await client.post("/x", content=b"{}", headers=headers)

    assert response.status_code == 415
    assert downstream.bodies == 0


@pytest.mark.unit
async def test_json_content_type_with_charset_is_accepted(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/x", content=b"{}", headers={"Content-Type": "application/json; charset=utf-8"}
    )

    assert response.status_code == 200


@pytest.mark.unit
async def test_nothing_is_read_or_checked_until_the_app_asks_for_the_body() -> None:
    reads = 0

    async def lazy_app(scope: Scope, receive: Receive, send: Send) -> None:
        # Answers without ever reading the body (an authentication failure, for instance).
        await send({"type": "http.response.start", "status": 401, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def receive() -> Message:
        nonlocal reads
        reads += 1
        return {"type": "http.request", "body": b"a" * 10, "more_body": False}

    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": "/x",
        "headers": [(b"content-type", b"text/plain"), (b"content-length", b"99999999")],
    }
    await BodyLimitMiddleware(lazy_app, max_bytes=MAX_BYTES)(scope, receive, send)

    assert sent[0]["status"] == 401  # the app's answer, not 415 or 413
    assert reads == 0


@pytest.mark.unit
async def test_stalled_body_is_408_after_the_read_timeout(downstream: Downstream) -> None:
    app = BodyLimitMiddleware(downstream, max_bytes=MAX_BYTES, read_timeout_s=0.05)
    sent: list[Message] = []

    async def receive() -> Message:
        await asyncio.sleep(3600)
        raise AssertionError("unreachable")

    async def send(message: Message) -> None:
        sent.append(message)

    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": "/x",
        "headers": [(b"content-type", b"application/json")],
    }
    await app(scope, receive, send)

    assert sent[0]["status"] == 408
    assert downstream.bodies == 0


@pytest.mark.unit
async def test_read_timeout_covers_the_whole_body_not_each_chunk(downstream: Downstream) -> None:
    app = BodyLimitMiddleware(downstream, max_bytes=MAX_BYTES, read_timeout_s=0.1)
    sent: list[Message] = []

    async def receive() -> (
        Message
    ):  # a slow-loris trickle: each chunk is quick, the end never comes
        await asyncio.sleep(0.03)
        return {"type": "http.request", "body": b"a", "more_body": True}

    async def send(message: Message) -> None:
        sent.append(message)

    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": "/x",
        "headers": [(b"content-type", b"application/json")],
    }
    await app(scope, receive, send)

    assert sent[0]["status"] == 408


@pytest.mark.unit
@pytest.mark.parametrize(
    "authorization",
    [None, "Basic dXNlcjpwYXNz", "Bearer", "Bearer  "],
    ids=["none", "basic", "bare", "blank"],
)
async def test_missing_bearer_is_401_at_once_when_required(
    downstream: Downstream, authorization: str | None
) -> None:
    app = BodyLimitMiddleware(downstream, max_bytes=MAX_BYTES, require_bearer=True)
    transport = httpx.ASGITransport(app=app)
    headers = dict(JSON)
    if authorization is not None:
        headers["Authorization"] = authorization

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        response = await http.post("/x", content=b"a" * (2 * MAX_BYTES), headers=headers)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert downstream.calls == 0


@pytest.mark.unit
async def test_a_bearer_header_lets_the_request_through_when_required(
    downstream: Downstream,
) -> None:
    app = BodyLimitMiddleware(downstream, max_bytes=MAX_BYTES, require_bearer=True)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        response = await http.post(
            "/x", content=b"{}", headers={**JSON, "Authorization": "Bearer some.jwt.value"}
        )

    assert response.status_code == 200


@pytest.mark.unit
async def test_get_without_body_is_not_subject_to_content_type_rules(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/health")

    assert response.status_code == 200
