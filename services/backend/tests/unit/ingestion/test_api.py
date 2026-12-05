"""Ingestion HTTP API over ASGI with fakes: auth, validation, errors, headers (B1-B3, B5, B6)."""

import asyncio
import base64
import gzip
import json
import tracemalloc
import uuid
import zlib
from collections.abc import AsyncIterator, Sequence
from datetime import timedelta
from typing import Any

import httpx
import pytest
from starlette.types import Message

from fleet.ingestion.application.use_cases.accept_telemetry_batch import AcceptTelemetryBatch
from fleet.ingestion.domain.points import AcceptedTelemetryPoint
from fleet.ingestion.domain.validation import PointValidationPolicy
from fleet.ingestion.interfaces.http.app import HttpConfig, IngestionDependencies, create_app
from fleet.shared.security import DeviceTokenVerifier
from fleet.shared.tracing import current_traceparent
from tests.fakes.clock import T0, FixedClock
from tests.fakes.event_publisher import RecordingEventPublisher
from tests.support.tokens import (
    AUDIENCE,
    DEVICE_ID,
    ISSUER,
    VEHICLE_ID,
    generate_key,
    mint_token,
    public_pem,
)

DEVICE_KEY = generate_key()
URL = "/v1/telemetry/batches"
RETRY_AFTER_S = 7
SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "cache-control": "no-store",
}


def _point(n: int, **overrides: Any) -> dict[str, Any]:
    point: dict[str, Any] = {
        "event_id": str(uuid.UUID(int=n)),
        "recorded_at": T0.isoformat().replace("+00:00", "Z"),
        "lat": 4.6533,
        "lon": -74.0836,
        "speed_kmh": 0.4,
    }
    point.update(overrides)
    return point


def _batch(*points: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "batch_id": str(uuid.UUID(int=999)),
        "device_sent_at": T0.isoformat().replace("+00:00", "Z"),
        "points": list(points),
        **extra,
    }


class ExplodingPublisher:
    async def publish_many(self, points: Sequence[AcceptedTelemetryPoint]) -> None:
        raise RuntimeError("secret internal detail at /srv/app/kafka.py")


def _headers(token: str | None = None) -> dict[str, str]:
    token = token or mint_token(DEVICE_KEY)
    return {"Authorization": f"Bearer {token}"}


class TraceCapturingPublisher:
    def __init__(self) -> None:
        self.seen: list[str | None] = []

    async def publish_many(self, points: Sequence[AcceptedTelemetryPoint]) -> None:
        self.seen.append(current_traceparent())


@pytest.fixture
def publisher() -> RecordingEventPublisher:
    return RecordingEventPublisher()


def _deps(publisher: Any) -> IngestionDependencies:
    policy = PointValidationPolicy(
        future_tolerance=timedelta(minutes=5), max_age=timedelta(hours=24)
    )
    return IngestionDependencies(
        accept_batch=AcceptTelemetryBatch(publisher, FixedClock(T0), policy),
        token_verifier=DeviceTokenVerifier(public_pem(DEVICE_KEY), ISSUER, AUDIENCE),
    )


def _app(publisher: Any) -> Any:
    return create_app(
        HttpConfig(max_body_bytes=1_048_576, publish_retry_after_s=RETRY_AFTER_S),
        _deps(publisher),
    )


@pytest.fixture
async def client(publisher: RecordingEventPublisher) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=_app(publisher), raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


def _assert_security_headers(response: httpx.Response) -> None:
    for name, value in SECURITY_HEADERS.items():
        assert response.headers.get(name) == value, name


# --- behavior -------------------------------------------------------------------------------


@pytest.mark.unit
async def test_valid_batch_is_accepted_with_the_identity_of_the_token(
    client: httpx.AsyncClient, publisher: RecordingEventPublisher
) -> None:
    response = await client.post(URL, json=_batch(_point(1), _point(2)), headers=_headers())

    assert response.status_code == 202
    assert response.json() == {
        "batch_id": str(uuid.UUID(int=999)),
        "accepted": [str(uuid.UUID(int=1)), str(uuid.UUID(int=2))],
        "rejected": [],
    }
    assert {(p.vehicle_id.value, p.device_id.value) for p in publisher.published} == {
        (VEHICLE_ID, DEVICE_ID)
    }


@pytest.mark.unit
async def test_partial_acceptance_reports_the_rejected_point(
    client: httpx.AsyncClient, publisher: RecordingEventPublisher
) -> None:
    batch = _batch(_point(1), _point(2), _point(3), _point(4, lat=91))

    response = await client.post(URL, json=batch, headers=_headers())

    assert response.status_code == 202
    body = response.json()
    assert len(body["accepted"]) == 3
    assert body["rejected"] == [{"event_id": str(uuid.UUID(int=4)), "reason": "out_of_range"}]
    assert len(publisher.published) == 3


@pytest.mark.unit
async def test_future_and_too_old_points_are_rejected_with_their_reason(
    client: httpx.AsyncClient,
) -> None:
    future = (T0 + timedelta(minutes=10)).isoformat()
    old = (T0 - timedelta(hours=25)).isoformat()
    batch = _batch(_point(1), _point(2, recorded_at=future), _point(3, recorded_at=old))

    response = await client.post(URL, json=batch, headers=_headers())

    reasons = {r["event_id"]: r["reason"] for r in response.json()["rejected"]}
    assert reasons == {
        str(uuid.UUID(int=2)): "future_timestamp",
        str(uuid.UUID(int=3)): "too_old",
    }


@pytest.mark.unit
async def test_all_points_rejected_is_422_and_nothing_is_published(
    client: httpx.AsyncClient, publisher: RecordingEventPublisher
) -> None:
    response = await client.post(URL, json=_batch(_point(1, lat=91)), headers=_headers())

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    assert publisher.published == []


@pytest.mark.unit
async def test_gzip_batch_is_accepted(client: httpx.AsyncClient) -> None:
    content = gzip.compress(json.dumps(_batch(_point(1))).encode())

    response = await client.post(
        URL,
        content=content,
        headers={**_headers(), "Content-Type": "application/json", "Content-Encoding": "gzip"},
    )

    assert response.status_code == 202


@pytest.mark.unit
async def test_unreadable_json_is_400(client: httpx.AsyncClient) -> None:
    response = await client.post(
        URL, content=b"{not json", headers={**_headers(), "Content-Type": "application/json"}
    )

    assert response.status_code == 400


@pytest.mark.unit
async def test_publish_failure_is_503_with_retry_after(
    publisher: RecordingEventPublisher,
) -> None:
    failing = RecordingEventPublisher(fail=True)
    transport = httpx.ASGITransport(app=_app(failing))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        response = await http.post(URL, json=_batch(_point(1)), headers=_headers())

    assert response.status_code == 503
    assert response.headers["retry-after"] == str(RETRY_AFTER_S)
    assert "accepted" not in response.json()
    _assert_security_headers(response)


@pytest.mark.unit
async def test_health_needs_no_authentication(client: httpx.AsyncClient) -> None:
    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.unit
async def test_request_id_is_echoed_when_sane_and_replaced_when_not(
    client: httpx.AsyncClient,
) -> None:
    sane = await client.get("/health", headers={"X-Request-ID": "abc-123"})
    hostile = await client.get("/health", headers={"X-Request-ID": "x\ninjected"})

    assert sane.headers["x-request-id"] == "abc-123"
    assert hostile.headers["x-request-id"] != "x\ninjected"
    uuid.UUID(hostile.headers["x-request-id"])


# --- abuse cases ----------------------------------------------------------------------------


def _alg_none_token() -> str:
    def b64(data: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    claims = {"sub": str(DEVICE_ID), "vid": str(VEHICLE_ID), "aud": AUDIENCE, "iss": ISSUER}
    return f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64(claims)}."


@pytest.mark.unit
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer garbage"},
        {"Authorization": "Basic dXNlcjpwYXNz"},
        {"Authorization": "Bearer "},
        {"Authorization": f"Bearer {_alg_none_token()}"},
        {"Authorization": f"Bearer {mint_token(generate_key())}"},
        {"Authorization": f"Bearer {mint_token(DEVICE_KEY, aud='fleet-dashboard')}"},
        {"Authorization": f"Bearer {mint_token(DEVICE_KEY, exp=1)}"},
    ],
    ids=[
        "no-token",
        "garbage",
        "basic-scheme",
        "empty-bearer",
        "alg-none",
        "other-key",
        "wrong-audience",
        "expired",
    ],
)
async def test_b1_missing_or_invalid_token_is_401_and_nothing_is_published(
    client: httpx.AsyncClient, publisher: RecordingEventPublisher, headers: dict[str, str]
) -> None:
    response = await client.post(URL, json=_batch(_point(1)), headers=headers)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert publisher.published == []
    _assert_security_headers(response)


@pytest.mark.unit
async def test_b2_batch_with_vehicle_id_is_422_and_nothing_is_published(
    client: httpx.AsyncClient, publisher: RecordingEventPublisher
) -> None:
    other_vehicle = str(uuid.UUID(int=12345))
    batch = _batch(_point(1), vehicle_id=other_vehicle)

    response = await client.post(URL, json=batch, headers=_headers())

    assert response.status_code == 422
    assert publisher.published == []
    assert other_vehicle not in response.text


@pytest.mark.unit
async def test_b2_point_with_vehicle_id_is_422(
    client: httpx.AsyncClient, publisher: RecordingEventPublisher
) -> None:
    batch = _batch(_point(1, vehicle_id=str(uuid.UUID(int=12345))))

    response = await client.post(URL, json=batch, headers=_headers())

    assert response.status_code == 422
    assert publisher.published == []


@pytest.mark.unit
async def test_b3_501_points_is_422(
    client: httpx.AsyncClient, publisher: RecordingEventPublisher
) -> None:
    points = [_point(n) for n in range(1, 502)]

    response = await client.post(URL, json=_batch(*points), headers=_headers())

    assert response.status_code == 422
    assert publisher.published == []


@pytest.mark.unit
async def test_b5_unexpected_error_is_a_generic_500_without_traceback() -> None:
    transport = httpx.ASGITransport(app=_app(ExplodingPublisher()), raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        response = await http.post(URL, json=_batch(_point(1)), headers=_headers())

    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert set(body) == {"type", "title", "status", "request_id"}
    assert body["request_id"] == response.headers["x-request-id"]
    for leaked in ("Traceback", "secret internal", "kafka.py", "RuntimeError"):
        assert leaked not in response.text
    _assert_security_headers(response)


@pytest.mark.unit
async def test_b6_security_headers_on_valid_and_error_responses(
    client: httpx.AsyncClient,
) -> None:
    responses = [
        await client.get("/health"),
        await client.post(URL, json=_batch(_point(1)), headers=_headers()),  # 202
        await client.post(URL, json=_batch(_point(1)), headers={}),  # 401
        await client.post(URL, json=_batch(), headers=_headers()),  # 422
        await client.post(URL, content=b"x", headers={**_headers(), "Content-Type": "text/plain"}),
        await client.get("/does-not-exist"),  # 404
        await client.put(URL, json={}, headers=_headers()),  # 405
    ]

    assert [r.status_code for r in responses] == [200, 202, 401, 422, 415, 404, 405]
    for response in responses:
        _assert_security_headers(response)


@pytest.mark.unit
async def test_traceparent_reaches_the_publisher_when_well_formed() -> None:
    capture = TraceCapturingPublisher()
    transport = httpx.ASGITransport(app=_app(capture))
    traceparent = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        await http.post(
            URL, json=_batch(_point(1)), headers={**_headers(), "traceparent": traceparent}
        )
        await http.post(URL, json=_batch(_point(2)), headers={**_headers(), "traceparent": "junk"})

    assert capture.seen == [traceparent, None]


# --- R1: authenticate before reading the body -------------------------------------------------


class _RecordedCall:
    """Drives the full ASGI stack by hand to observe how much of the body gets read."""

    def __init__(
        self, chunks: list[bytes], headers: dict[str, str], *, stalls: bool = False
    ) -> None:
        self._chunks = list(chunks)
        self._stalls = stalls  # after the last chunk the client goes quiet instead of finishing
        self.reads = 0
        self.responses: list[Message] = []
        self._headers = headers

    async def _receive(self) -> Message:
        self.reads += 1
        if not self._chunks:
            await asyncio.sleep(3600)  # a client that stops sending
        chunk = self._chunks.pop(0)
        return {
            "type": "http.request",
            "body": chunk,
            "more_body": self._stalls or bool(self._chunks),
        }

    async def _send(self, message: Message) -> None:
        self.responses.append(message)

    async def run(self, app: Any) -> int:
        scope = {
            "type": "http",
            "method": "POST",
            "path": URL,
            "raw_path": URL.encode(),
            "query_string": b"",
            "root_path": "",
            "scheme": "http",
            "http_version": "1.1",
            "client": ("127.0.0.1", 50000),
            "server": ("test", 80),
            "headers": [(k.lower().encode(), v.encode()) for k, v in self._headers.items()],
        }
        await app(scope, self._receive, self._send)
        return int(self.responses[0]["status"])


@pytest.mark.unit
async def test_r1_two_megabyte_body_without_token_is_401_and_never_read() -> None:
    call = _RecordedCall([b"a" * 400_000] * 5, {"Content-Type": "application/json"})

    status = await call.run(_app(RecordingEventPublisher()))

    assert status == 401
    assert call.reads == 0


@pytest.mark.unit
async def test_r1_gzip_bomb_without_token_is_401_and_never_inflated() -> None:
    compressor = zlib.compressobj(wbits=zlib.MAX_WBITS | 16)
    zeros = bytes(1_048_576)
    bomb = b"".join(compressor.compress(zeros) for _ in range(100)) + compressor.flush()
    call = _RecordedCall([bomb], {"Content-Type": "application/json", "Content-Encoding": "gzip"})

    tracemalloc.start()
    try:
        status = await call.run(_app(RecordingEventPublisher()))
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert status == 401
    assert call.reads == 0
    assert peak < 1_048_576


@pytest.mark.unit
@pytest.mark.parametrize(
    "headers",
    [
        {"Content-Type": "text/plain"},
        {"Content-Type": "application/json", "Content-Encoding": "br"},
    ],
    ids=["text", "brotli"],
)
async def test_r1_unsupported_format_without_token_is_401_not_415(
    client: httpx.AsyncClient, headers: dict[str, str]
) -> None:
    response = await client.post(URL, content=b"{}", headers=headers)

    assert response.status_code == 401


@pytest.mark.unit
async def test_r1_two_megabyte_body_with_token_is_413_and_nothing_is_published(
    client: httpx.AsyncClient, publisher: RecordingEventPublisher
) -> None:
    response = await client.post(
        URL,
        content=b"a" * 2_097_152,
        headers={**_headers(), "Content-Type": "application/json"},
    )

    assert response.status_code == 413
    assert publisher.published == []


@pytest.mark.unit
async def test_r1_slow_body_with_token_times_out_with_408() -> None:
    config = HttpConfig(
        max_body_bytes=1_048_576, publish_retry_after_s=RETRY_AFTER_S, body_read_timeout_s=0.05
    )
    app = create_app(config, _deps(RecordingEventPublisher()))
    call = _RecordedCall(
        [b'{"batch_id": '], {**_headers(), "Content-Type": "application/json"}, stalls=True
    )

    status = await call.run(app)

    assert status == 408


@pytest.mark.unit
async def test_a_request_id_with_a_trailing_newline_is_replaced(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/health", headers={"X-Request-ID": "abc-123\n"})

    assert response.headers["x-request-id"] != "abc-123\n"
    uuid.UUID(response.headers["x-request-id"])


@pytest.mark.unit
async def test_app_without_dependencies_fails_with_a_clear_error() -> None:
    app = create_app(HttpConfig(max_body_bytes=1_048_576, publish_retry_after_s=1))
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=True)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        with pytest.raises(RuntimeError, match="dependencies are not configured"):
            await http.post(URL, json=_batch(_point(1)), headers=_headers())
