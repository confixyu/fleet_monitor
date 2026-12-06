"""`fleet_api` adapters against real PostgreSQL (role `fleet_api`) and a real Kafka broker."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import asyncpg
import psycopg
import pytest
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from argon2 import PasswordHasher

from fleet.fleet_api.application.live_fleet_feed import LiveFleetFeed
from fleet.fleet_api.infrastructure.argon2_password_hasher import Argon2PasswordHasher
from fleet.fleet_api.infrastructure.postgres_fleet_read_repository import (
    PostgresFleetReadRepository,
)
from fleet.fleet_api.infrastructure.postgres_operator_repository import (
    PostgresOperatorRepository,
)
from fleet.fleet_api.interfaces.kafka.feed_consumer import (
    ALERT_KIND,
    STATE_KIND,
    FeedConsumer,
    FeedConsumerConfig,
)
from fleet.shared.clock import SystemClock
from fleet.shared.resilience import BackoffPolicy
from tests.fakes.feed_kafka_client import ALERT_TOPIC, STATE_TOPIC
from tests.integration.conftest import KafkaBroker, TestDatabase
from tests.integration.db_tools import upgrade
from tests.integration.kafka_tools import create_topic
from tests.support.feed_messages import alert_message, state_message

from bootstrap_roles import bootstrap_roles  # isort: skip - resolved through db_tools' sys.path
from seeds.operators import seed_operator  # isort: skip

pytestmark = pytest.mark.integration

FLEET_API_PASSWORD = "fleet-api-secret"  # noqa: S105 - throwaway database
QUERY_TIMEOUT_S = 10.0
WAIT_TIMEOUT_S = 30.0
ZONE_ID = uuid.UUID(int=900)
T0 = datetime(2026, 12, 5, 15, 0, 0, tzinfo=UTC)
POINT = "ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography"


@pytest.fixture
async def pool(database: TestDatabase) -> AsyncIterator[asyncpg.Pool]:
    upgrade(database.sqlalchemy_url())
    bootstrap_roles(database.conninfo(), {"fleet_api": FLEET_API_PASSWORD})
    with psycopg.connect(database.conninfo()) as connection:
        seed_operator(connection, "operator@example.com", "a-long-operator-password")
        connection.execute(
            "INSERT INTO fleet.zones (id, name, zone_type, area) VALUES (%s, 'North Port', "
            "'critical', ST_GeogFromText('POLYGON((-74.1 4.6, -74.0 4.6, -74.0 4.7, -74.1 4.6))'))",
            (ZONE_ID,),
        )
    fleet_pool = await asyncpg.create_pool(
        host=database.server.host,
        port=database.server.port,
        database=database.name,
        user="fleet_api",
        password=FLEET_API_PASSWORD,
        min_size=1,
        max_size=2,
    )
    assert fleet_pool is not None
    try:
        yield fleet_pool
    finally:
        await fleet_pool.close()


def _vehicle(
    database: TestDatabase,
    number: int,
    status: str = "moving",
    zone: uuid.UUID | None = None,
    stopped_since: datetime | None = None,
) -> None:
    stopped_since = stopped_since or (T0 if status == "stopped" else None)
    with psycopg.connect(database.conninfo()) as connection:
        connection.execute(
            "INSERT INTO fleet.vehicles (id, plate) VALUES (%s, %s)",
            (uuid.UUID(int=number), f"ABC{number:03d}"),
        )
        connection.execute(
            "INSERT INTO fleet.vehicle_state (vehicle_id, last_location, last_seen_at, "  # noqa: S608
            "last_received_at, speed_kmh, status, stopped_since, current_zone_id) "
            f"VALUES (%s, {POINT}, %s, %s, 12.5, %s, %s, %s)",
            (
                uuid.UUID(int=number),
                -74.08,
                4.65 + number / 1000,
                T0,
                T0,
                status,
                stopped_since,
                zone,
            ),
        )


def _alert(
    database: TestDatabase, number: int, status: str = "open", severity: str = "critical"
) -> None:
    with psycopg.connect(database.conninfo()) as connection:
        connection.execute(
            "INSERT INTO fleet.stops (id, vehicle_id, zone_id, location, started_at) "  # noqa: S608
            f"VALUES (%s, %s, %s, {POINT}, %s)",
            (uuid.UUID(int=20_000 + number), uuid.UUID(int=number), ZONE_ID, -74.08, 4.65, T0),
        )
        connection.execute(
            "INSERT INTO fleet.alerts (id, alert_type, severity, vehicle_id, stop_id, zone_id, "
            "triggered_at, status) VALUES (%s, 'PROLONGED_STOP_IN_CRITICAL_ZONE', %s, "
            "%s, %s, %s, %s, %s)",
            (
                uuid.UUID(int=10_000 + number),
                severity,
                uuid.UUID(int=number),
                uuid.UUID(int=20_000 + number),
                ZONE_ID,
                T0 + timedelta(minutes=number),
                status,
            ),
        )


async def test_vehicles_are_read_with_position_status_and_zone(
    database: TestDatabase, pool: asyncpg.Pool
) -> None:
    _vehicle(database, 1)
    _vehicle(database, 2, "stopped", ZONE_ID)

    vehicles = await PostgresFleetReadRepository(pool, QUERY_TIMEOUT_S).list_vehicles()

    first, second = sorted(vehicles, key=lambda v: v.plate)
    assert (first.plate, first.status, first.zone, first.stopped_since) == (
        "ABC001",
        "moving",
        None,
        None,
    )
    assert first.lat == pytest.approx(4.651)
    assert first.lon == pytest.approx(-74.08)
    assert first.speed_kmh == pytest.approx(12.5)
    assert first.last_seen_at == T0
    assert second.status == "stopped"
    assert second.stopped_since == T0
    assert second.zone is not None
    assert (second.zone.id, second.zone.name, second.zone.zone_type) == (
        ZONE_ID,
        "North Port",
        "critical",
    )


async def test_only_open_alerts_come_back_most_recent_first_and_limited(
    database: TestDatabase, pool: asyncpg.Pool
) -> None:
    for number in (1, 2, 3, 4):
        _vehicle(database, number)
    _alert(database, 1)
    _alert(database, 2)
    _alert(database, 3, status="resolved")
    _alert(database, 4)

    repository = PostgresFleetReadRepository(pool, QUERY_TIMEOUT_S)
    alerts = await repository.list_open_alerts(limit=10)
    limited = await repository.list_open_alerts(limit=1)

    assert [a.plate for a in alerts] == ["ABC004", "ABC002", "ABC001"]
    assert [a.plate for a in limited] == ["ABC004"]
    assert alerts[0].zone is not None
    assert alerts[0].zone.name == "North Port"
    assert "ABC004" in alerts[0].message
    assert alerts[0].severity == "critical"


DEPOT_ID = uuid.UUID(int=901)


def _depot(database: TestDatabase) -> None:
    with psycopg.connect(database.conninfo()) as connection:
        connection.execute(
            "INSERT INTO fleet.zones (id, name, zone_type, area) VALUES (%s, 'Main Depot', "
            "'depot', ST_GeogFromText('POLYGON((-74.3 4.6, -74.2 4.6, -74.2 4.7, -74.3 4.6))'))",
            (DEPOT_ID,),
        )


async def test_stopped_vehicles_are_selected_by_minutes_and_zone_type_oldest_first(
    database: TestDatabase, pool: asyncpg.Pool
) -> None:
    _depot(database)
    _vehicle(database, 1, "stopped", ZONE_ID, stopped_since=T0 - timedelta(minutes=25))
    _vehicle(database, 2, "stopped", ZONE_ID, stopped_since=T0 - timedelta(minutes=10))
    _vehicle(database, 3, "stopped", DEPOT_ID, stopped_since=T0 - timedelta(minutes=40))
    _vehicle(database, 4, "stopped", None, stopped_since=T0 - timedelta(minutes=90))
    _vehicle(database, 5, "moving", ZONE_ID)
    repository = PostgresFleetReadRepository(pool, QUERY_TIMEOUT_S)
    cutoff = T0 - timedelta(minutes=20)

    critical = await repository.list_stopped(cutoff, "critical")
    anywhere = await repository.list_stopped(cutoff, None)
    exactly = await repository.list_stopped(T0 - timedelta(minutes=25), "critical")

    assert [v.plate for v in critical] == ["ABC001"]
    assert critical[0].stopped_since == T0 - timedelta(minutes=25)
    assert critical[0].zone is not None
    assert critical[0].zone.zone_type == "critical"
    assert [v.plate for v in anywhere] == ["ABC004", "ABC003", "ABC001"]
    assert [v.plate for v in exactly] == ["ABC001"]  # the boundary is inclusive


async def test_a_vehicle_is_found_by_exact_plate(
    database: TestDatabase, pool: asyncpg.Pool
) -> None:
    _vehicle(database, 1)
    _vehicle(database, 2)
    repository = PostgresFleetReadRepository(pool, QUERY_TIMEOUT_S)

    found = await repository.list_vehicles(plate="ABC002")
    prefix = await repository.list_vehicles(plate="ABC00")
    everyone = await repository.list_vehicles()

    assert [v.plate for v in found] == ["ABC002"]
    assert prefix == []
    assert len(everyone) == 2


async def test_alerts_are_filtered_by_severity(database: TestDatabase, pool: asyncpg.Pool) -> None:
    for number in (1, 2, 3):
        _vehicle(database, number)
    _alert(database, 1, severity="critical")
    _alert(database, 2, severity="warning")
    _alert(database, 3, severity="warning", status="resolved")
    repository = PostgresFleetReadRepository(pool, QUERY_TIMEOUT_S)

    warnings = await repository.list_open_alerts(limit=10, severity="warning")
    infos = await repository.list_open_alerts(limit=10, severity="info")

    assert [a.plate for a in warnings] == ["ABC002"]
    assert infos == []


async def test_an_enabled_operator_is_found_by_email_and_a_disabled_one_is_not(
    database: TestDatabase, pool: asyncpg.Pool
) -> None:
    repository = PostgresOperatorRepository(pool, QUERY_TIMEOUT_S)

    found = await repository.find_enabled_by_email("operator@example.com")
    unknown = await repository.find_enabled_by_email("nobody@example.com")
    with psycopg.connect(database.conninfo()) as connection:
        connection.execute("UPDATE auth.operators SET disabled_at = now()")
    disabled = await repository.find_enabled_by_email("operator@example.com")

    assert found is not None
    assert found.role == "operator"
    assert found.password_hash.startswith("$argon2id$")
    assert unknown is None
    assert disabled is None


async def test_the_hasher_accepts_the_seeded_password_and_rejects_others() -> None:
    hasher = Argon2PasswordHasher()
    stored = PasswordHasher().hash("a-long-operator-password")

    assert await hasher.verify(stored, "a-long-operator-password") is True
    assert await hasher.verify(stored, "wrong") is False
    assert await hasher.verify("not-a-hash", "anything") is False
    await hasher.verify_unknown("anything")  # must not raise


async def test_the_consumer_hands_published_events_of_both_topics_to_the_feed(
    kafka_broker: KafkaBroker,
) -> None:
    await create_topic(kafka_broker.bootstrap_servers, STATE_TOPIC, 3)
    await create_topic(kafka_broker.bootstrap_servers, ALERT_TOPIC, 1)
    feed = LiveFleetFeed(SystemClock(), 0.05, 1000, 50)
    subscription = feed.subscribe()
    stop = asyncio.Event()
    kafka = AIOKafkaConsumer(
        STATE_TOPIC,
        ALERT_TOPIC,
        bootstrap_servers=kafka_broker.bootstrap_servers,
        group_id=f"fleet-api-{uuid.uuid4()}",
        enable_auto_commit=False,
        auto_offset_reset="latest",
    )
    await kafka.start()
    consumer = FeedConsumer(
        kafka,
        feed,
        {STATE_TOPIC: STATE_KIND, ALERT_TOPIC: ALERT_KIND},
        FeedConsumerConfig(500, 200, BackoffPolicy(0.01, 0.05)),
        stop,
    )
    await consumer.pin_to_latest()
    producer = AIOKafkaProducer(bootstrap_servers=kafka_broker.bootstrap_servers)
    await producer.start()
    task = asyncio.create_task(consumer.run())
    try:
        # Published right after `pin_to_latest`: none may be lost.
        for vehicle in range(1, 7):
            await producer.send_and_wait(
                STATE_TOPIC, state_message(vehicle), key=str(vehicle).encode()
            )
        await producer.send_and_wait(ALERT_TOPIC, alert_message(1))
        await producer.send_and_wait(ALERT_TOPIC, alert_message(1))  # redelivered
        vehicles: set[str] = set()
        alerts: list[uuid.UUID] = []
        async with asyncio.timeout(WAIT_TIMEOUT_S):
            while len(vehicles) < 6 or not alerts:
                batch = subscription.poll()
                vehicles.update(v.plate for v in batch.vehicles)
                alerts.extend(a.id for a in batch.alerts)
                await asyncio.sleep(0.05)
        await asyncio.sleep(0.5)
        alerts.extend(a.id for a in subscription.poll().alerts)
    finally:
        stop.set()
        await asyncio.wait_for(task, WAIT_TIMEOUT_S)
        await producer.stop()
        await kafka.stop()

    assert vehicles == {f"ABC{n:03d}" for n in range(1, 7)}
    assert alerts == [uuid.UUID(int=10_001)]
