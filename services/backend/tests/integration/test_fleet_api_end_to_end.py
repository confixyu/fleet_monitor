"""The whole `fleet_api` process through `bootstrap`: real PostgreSQL, real Kafka, real lifespan."""

import time
import uuid
from collections.abc import AsyncIterator
from http.cookies import SimpleCookie
from pathlib import Path

import httpx
import psycopg
import pytest
from aiokafka import AIOKafkaProducer

from fleet.fleet_api.bootstrap import build_app
from fleet.shared.config import FleetApiSettings, load_fleet_api_settings
from tests.fakes.feed_kafka_client import ALERT_TOPIC, STATE_TOPIC
from tests.integration.conftest import KafkaBroker, TestDatabase
from tests.integration.db_tools import upgrade
from tests.integration.kafka_tools import create_topic
from tests.support.feed_messages import alert_message, state_message
from tests.support.lifespan import running
from tests.support.sse import open_stream
from tests.support.tokens import generate_key, private_pem, public_pem

from bootstrap_roles import bootstrap_roles  # isort: skip - resolved through db_tools' sys.path
from seeds.operators import seed_operator  # isort: skip

pytestmark = pytest.mark.integration

ORIGIN = "http://localhost:8080"
EMAIL = "operator@example.com"
PASSWORD = "a-long-operator-password"  # noqa: S105 - throwaway database
DB_PASSWORD = "fleet-api-secret"  # noqa: S105 - throwaway database
SHUTDOWN_BUDGET_S = 10.0


def _settings(
    database: TestDatabase, broker: KafkaBroker, tmp_path: Path, **extra: str
) -> FleetApiSettings:
    key = generate_key()
    private, public, secret = (tmp_path / n for n in ("private.pem", "public.pem", "db_password"))
    private.write_bytes(private_pem(key))
    public.write_bytes(public_pem(key))
    secret.write_text(DB_PASSWORD + "\n")
    return load_fleet_api_settings(
        {
            "KAFKA_BOOTSTRAP_SERVERS": broker.bootstrap_servers,
            "DB_HOST": database.server.host,
            "DB_PORT": str(database.server.port),
            "DB_NAME": database.name,
            "FLEET_API_DB_PASSWORD_FILE": str(secret),
            "SESSION_JWT_PRIVATE_KEY_PATH": str(private),
            "SESSION_JWT_PUBLIC_KEY_PATH": str(public),
            "JWT_ISSUER": "fleet-monitor",
            "ALLOWED_ORIGIN": ORIGIN,
            **extra,
        }
    )


async def _prepare(database: TestDatabase, broker: KafkaBroker) -> None:
    upgrade(database.sqlalchemy_url())
    bootstrap_roles(database.conninfo(), {"fleet_api": DB_PASSWORD})
    await create_topic(broker.bootstrap_servers, STATE_TOPIC, 3)
    await create_topic(broker.bootstrap_servers, ALERT_TOPIC, 1)


@pytest.fixture
async def service(
    database: TestDatabase, kafka_broker: KafkaBroker, tmp_path: Path
) -> AsyncIterator[httpx.AsyncClient]:
    await _prepare(database, kafka_broker)
    with psycopg.connect(database.conninfo()) as connection:
        seed_operator(connection, EMAIL, PASSWORD)
        connection.execute(
            "INSERT INTO fleet.vehicles (id, plate) VALUES (%s, 'ABC001')", (uuid.UUID(int=1),)
        )
        connection.execute(
            "INSERT INTO fleet.vehicle_state (vehicle_id, last_location, last_seen_at, "
            "last_received_at, speed_kmh, status) VALUES (%s, "
            "ST_SetSRID(ST_MakePoint(-74.08, 4.65), 4326)::geography, now(), now(), 10, 'moving')",
            (uuid.UUID(int=1),),
        )
    settings = _settings(
        database, kafka_broker, tmp_path, STREAM_WINDOW_S="0.05", STREAM_HEARTBEAT_S="5"
    )
    app = build_app(settings)
    async with running(app):
        service = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        service.app = app  # type: ignore[attr-defined]
        try:
            yield service
        finally:
            await service.aclose()


async def _login_cookie(service: httpx.AsyncClient) -> dict[str, str]:
    response = await service.post(
        "/v1/auth/login", json={"email": EMAIL, "password": PASSWORD}, headers={"Origin": ORIGIN}
    )
    assert response.status_code == 204
    token = SimpleCookie(response.headers["set-cookie"])["session"].value
    return {"cookie": f"session={token}"}


async def test_login_reads_and_the_live_stream_work_end_to_end(
    service: httpx.AsyncClient, kafka_broker: KafkaBroker
) -> None:
    session = await _login_cookie(service)

    vehicles = await service.get("/v1/vehicles", headers=session)
    stream = await open_stream(service.app, "/v1/stream", session)  # type: ignore[attr-defined]
    producer = AIOKafkaProducer(bootstrap_servers=kafka_broker.bootstrap_servers)
    await producer.start()
    try:
        snapshot = (await stream.next_events(1))[0]
        await producer.send_and_wait(STATE_TOPIC, state_message(1, seconds=30), key=b"1")
        await producer.send_and_wait(ALERT_TOPIC, alert_message(1))
        events = await stream.next_events(2)
    finally:
        await producer.stop()
        await stream.close()

    assert vehicles.status_code == 200
    assert [v["plate"] for v in vehicles.json()] == ["ABC001"]
    assert snapshot.event == "snapshot"
    assert [v["plate"] for v in snapshot.data["vehicles"]] == ["ABC001"]
    assert {e.event for e in events} == {"vehicles.updated", "alert.created"}
    assert (await service.get("/health")).json() == {"status": "ok"}


async def test_the_health_check_stays_up_and_an_anonymous_stream_is_refused(
    service: httpx.AsyncClient,
) -> None:
    assert (await service.get("/v1/stream")).status_code == 401
    assert (await service.get("/health")).status_code == 200


async def test_shutdown_is_orderly_and_bounded(
    database: TestDatabase, kafka_broker: KafkaBroker, tmp_path: Path
) -> None:
    """Leaving the lifespan closes the consumer and the pool well within the deadline."""
    await _prepare(database, kafka_broker)
    app = build_app(_settings(database, kafka_broker, tmp_path))

    async with running(app):
        started = time.monotonic()
    elapsed = time.monotonic() - started

    assert elapsed < SHUTDOWN_BUDGET_S
