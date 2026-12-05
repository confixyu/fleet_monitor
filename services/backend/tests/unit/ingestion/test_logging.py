"""Ingestion logs carry ids and counts, never coordinates, tokens or bodies (control D5)."""

import io
import json
import logging
import uuid
from collections.abc import Iterator
from datetime import timedelta

import httpx
import pytest

from fleet.ingestion.application.use_cases.accept_telemetry_batch import AcceptTelemetryBatch
from fleet.ingestion.domain.validation import PointValidationPolicy
from fleet.ingestion.interfaces.http.app import HttpConfig, IngestionDependencies, create_app
from fleet.shared.logging import configure_logging
from fleet.shared.security import DeviceTokenVerifier
from tests.fakes.clock import T0, FixedClock
from tests.fakes.event_publisher import RecordingEventPublisher
from tests.support.tokens import AUDIENCE, ISSUER, generate_key, mint_token, public_pem

KEY = generate_key()
BATCH_ID = uuid.UUID(int=999)
LAT, LON = 4.653312345, -74.083698765


@pytest.fixture
def log_stream() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    configure_logging(service="ingestion", level="DEBUG", stream=stream)
    yield stream
    logging.getLogger().handlers.clear()


@pytest.fixture
async def client() -> httpx.AsyncClient:
    policy = PointValidationPolicy(timedelta(minutes=5), timedelta(hours=24))
    app = create_app(
        HttpConfig(max_body_bytes=1_048_576, publish_retry_after_s=5),
        IngestionDependencies(
            accept_batch=AcceptTelemetryBatch(RecordingEventPublisher(), FixedClock(T0), policy),
            token_verifier=DeviceTokenVerifier(public_pem(KEY), ISSUER, AUDIENCE),
        ),
    )
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def _body() -> dict[str, object]:
    stamp = T0.isoformat()
    points = [
        {"event_id": str(uuid.UUID(int=n)), "recorded_at": stamp, "lat": LAT, "lon": LON}
        for n in (1, 2)
    ]
    points.append({"event_id": str(uuid.UUID(int=3)), "recorded_at": stamp, "lat": 91, "lon": LON})
    return {"batch_id": str(BATCH_ID), "device_sent_at": stamp, "points": points}


def _entries(stream: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


@pytest.mark.unit
async def test_accepted_batch_logs_ids_and_counts_without_sensitive_data(
    client: httpx.AsyncClient, log_stream: io.StringIO
) -> None:
    token = mint_token(KEY)

    response = await client.post(
        "/v1/telemetry/batches", json=_body(), headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 202
    raw = log_stream.getvalue()
    for leaked in (str(LAT), str(LON), token, "Bearer", "recorded_at", "event_id"):
        assert leaked not in raw
    (entry,) = [e for e in _entries(log_stream) if e["event"] == "batch_accepted"]
    assert entry["batch_id"] == str(BATCH_ID)
    assert (entry["accepted"], entry["rejected"]) == (2, 1)
    assert entry["service"] == "ingestion"
    assert entry["request_id"] == response.headers["x-request-id"]


@pytest.mark.unit
async def test_failed_authentication_logs_the_reason_but_not_the_token(
    client: httpx.AsyncClient, log_stream: io.StringIO
) -> None:
    expired = mint_token(KEY, exp=1)

    response = await client.post(
        "/v1/telemetry/batches", json=_body(), headers={"Authorization": f"Bearer {expired}"}
    )

    assert response.status_code == 401
    raw = log_stream.getvalue()
    assert expired not in raw
    assert str(LAT) not in raw
    (entry,) = [e for e in _entries(log_stream) if e["event"] == "auth_failed"]
    assert entry["reason"] == "expired"
    assert entry["level"] == "WARNING"
