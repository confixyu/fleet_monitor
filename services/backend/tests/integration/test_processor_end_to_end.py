"""The whole processor on real Kafka and TimescaleDB: points in, state, alerts and events out."""

import asyncio
import contextlib
import json
import socket
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import jsonschema
import psycopg
import pytest
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer, TopicPartition

from fleet.processor.bootstrap import run_processor
from fleet.processor.infrastructure.outbox_relay import OUTBOX_RELAY_ADVISORY_LOCK_KEY
from fleet.shared.config import ProcessorSettings, load_processor_settings
from tests.integration.conftest import KafkaBroker, TestDatabase
from tests.integration.kafka_tools import create_topic
from tests.integration.tracking_tools import PROCESSOR_PASSWORD, insert_zone, processor_pool, rows
from tests.support.telemetry_messages import T0, point_message
from tests.support.tracking import CRITICAL, HERE

pytestmark = pytest.mark.integration

RAW_TOPIC = "telemetry.raw.v1"
STATE_TOPIC = "vehicle.state-changed.v1"
ALERT_TOPIC = "alerts.v1"
DLQ_TOPIC = "telemetry.raw.dlq.v1"
PARTITIONS = 3
WAIT_TIMEOUT_S = 60.0
POLL_INTERVAL_S = 0.1
QUIET_S = 1.5  # how long a topic must stay silent to count as "nothing more is coming"
CONTRACTS = Path(__file__).resolve().parents[4] / "contracts"
STATE_SCHEMA = json.loads((CONTRACTS / "vehicle-state-changed.v1.schema.json").read_text())
ALERT_SCHEMA = json.loads((CONTRACTS / "alert.v1.schema.json").read_text())
# A small alert threshold (the demo value of the design) and a short confirmation of the stop,
# so a few points 15 s apart in event time are enough: stop confirmed at 15 s, alert at 60 s.
STOP_ALERT_MINUTES = "1"
STOP_MIN_SECONDS = "10"
POINT_STEP_S = 15
POINTS_IN_STOP = 13  # 3 minutes of event time
NEVER_S = "3600"  # a periodic task that must not run during the test
ENV_FAST_RELAY = {"OUTBOX_RELAY_INTERVAL_S": "0.1", "SWEEP_INTERVAL_S": NEVER_S}


@dataclass
class System:
    broker: KafkaBroker
    database: TestDatabase
    password_file: Path
    health_port: int

    def settings(self, **overrides: str) -> ProcessorSettings:
        environ = {
            "KAFKA_BOOTSTRAP_SERVERS": self.broker.bootstrap_servers,
            "DB_HOST": self.database.server.host,
            "DB_PORT": str(self.database.server.port),
            "DB_NAME": self.database.name,
            "PROCESSOR_DB_PASSWORD_FILE": str(self.password_file),
            "STOP_ALERT_MINUTES": STOP_ALERT_MINUTES,
            "STOP_MIN_SECONDS": STOP_MIN_SECONDS,
            "HEALTH_PORT": str(self.health_port),
            "CONSUMER_TIMEOUT_MS": "100",
            **overrides,
        }
        return load_processor_settings(environ)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return port


@pytest.fixture
async def system(
    kafka_broker: KafkaBroker, database: TestDatabase, tmp_path: Path
) -> AsyncIterator[System]:
    for topic in (RAW_TOPIC, STATE_TOPIC, ALERT_TOPIC, DLQ_TOPIC):
        await create_topic(kafka_broker.bootstrap_servers, topic, PARTITIONS)
    password_file = tmp_path / "processor_rw_password"
    password_file.write_text(PROCESSOR_PASSWORD)
    # Migrated database with vehicles 1 to 3 (plates ABC001..ABC003) and a critical zone.
    async with processor_pool(database):
        insert_zone(database, CRITICAL, (HERE.lat, HERE.lon))
        yield System(kafka_broker, database, password_file, _free_port())


@contextlib.asynccontextmanager
async def running(settings: ProcessorSettings) -> AsyncIterator[None]:
    """Run the real processor; on exit send it the stop signal and require an orderly end."""
    stop = asyncio.Event()
    task = asyncio.create_task(run_processor(settings, stop))
    try:
        yield
    finally:
        stop.set()
        await asyncio.wait_for(task, WAIT_TIMEOUT_S)  # re-raises anything that crashed


async def _eventually(condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(WAIT_TIMEOUT_S):
        while not condition():  # noqa: ASYNC110 - polls the database
            await asyncio.sleep(POLL_INTERVAL_S)


def _stop_messages() -> list[bytes]:
    """Vehicle 1 standing still inside the critical zone, built once so a replay is identical."""
    position = {"lat": HERE.lat, "lon": HERE.lon, "accuracy_m": 5.0}
    return [
        point_message(1, step * POINT_STEP_S, position=position, speed_kmh=0.4)
        for step in range(POINTS_IN_STOP)
    ]


async def _publish(broker: KafkaBroker, messages: list[bytes]) -> None:
    producer = AIOKafkaProducer(bootstrap_servers=broker.bootstrap_servers, acks="all")
    await producer.start()
    try:
        for message in messages:
            await producer.send_and_wait(RAW_TOPIC, message, key=str(uuid.UUID(int=1)).encode())
    finally:
        await producer.stop()


async def _committed_total(broker: KafkaBroker) -> int:
    """Offsets committed by the processor's group, read without joining the group."""
    reader = AIOKafkaConsumer(
        bootstrap_servers=broker.bootstrap_servers, group_id="processor", enable_auto_commit=False
    )
    await reader.start()
    try:
        total = 0
        for partition in range(PARTITIONS):
            total += await reader.committed(TopicPartition(RAW_TOPIC, partition)) or 0
        return total
    finally:
        await reader.stop()


async def _read_topics(broker: KafkaBroker) -> dict[str, list[dict[str, Any]]]:
    """Everything on the event topics, once they stay quiet for `QUIET_S`."""
    consumer = AIOKafkaConsumer(
        bootstrap_servers=broker.bootstrap_servers, enable_auto_commit=False
    )
    await consumer.start()
    try:
        consumer.assign(
            [TopicPartition(t, p) for t in (STATE_TOPIC, ALERT_TOPIC) for p in range(PARTITIONS)]
        )
        await consumer.seek_to_beginning()
        found: dict[str, list[dict[str, Any]]] = {STATE_TOPIC: [], ALERT_TOPIC: []}
        async with asyncio.timeout(WAIT_TIMEOUT_S):
            while True:
                batches = await consumer.getmany(timeout_ms=int(QUIET_S * 1000))
                if not batches:
                    return found
                for batch in batches.values():
                    for record in batch:
                        found[record.topic].append(json.loads(record.value))
    finally:
        await consumer.stop()


def _as_set(events: dict[str, list[dict[str, Any]]]) -> set[str]:
    return {json.dumps(e, sort_keys=True) for topic in events.values() for e in topic}


def _validate(events: dict[str, list[dict[str, Any]]]) -> None:
    checker = jsonschema.FormatChecker()
    for payload in events[STATE_TOPIC]:
        jsonschema.validate(payload, STATE_SCHEMA, format_checker=checker)
    for payload in events[ALERT_TOPIC]:
        jsonschema.validate(payload, ALERT_SCHEMA, format_checker=checker)


def _count(system: System, query: str) -> int:
    return int(rows(system.database, query)[0][0])


def _pending(system: System) -> int:
    return _count(system, "SELECT count(*) FROM fleet.outbox WHERE published_at IS NULL")


def _alerts(system: System) -> int:
    return _count(system, "SELECT count(*) FROM fleet.alerts")


async def test_a_vehicle_stopped_in_a_critical_zone_is_stopped_alerted_and_published(
    system: System,
) -> None:
    async with running(system.settings(**ENV_FAST_RELAY)):
        await _publish(system.broker, _stop_messages())
        await _eventually(lambda: _alerts(system) == 1)
        await _eventually(lambda: _pending(system) == 0 and _published(system) > 0)
        async with httpx.AsyncClient() as http:
            health = await http.get(f"http://127.0.0.1:{system.health_port}/health")
        events = await _read_topics(system.broker)

    assert health.status_code == 200  # the consumer, the relay and the sweeper are all alive
    [state] = rows(
        system.database,
        "SELECT status, current_zone_id, stopped_since FROM fleet.vehicle_state "
        "WHERE vehicle_id = %s",
        (uuid.UUID(int=1),),
    )
    assert state[:2] == ("stopped", CRITICAL.id.value)
    assert state[2].isoformat() == T0.isoformat()  # the stop began at the first slow point
    assert _count(system, "SELECT count(*) FROM fleet.stops WHERE ended_at IS NULL") == 1
    _validate(events)
    [alert] = events[ALERT_TOPIC]
    assert alert["zone"]["id"] == str(CRITICAL.id.value)
    assert alert["plate"] == "ABC001"
    last_state = max(events[STATE_TOPIC], key=lambda e: e["last_seen_at"])
    assert (last_state["status"], last_state["zone"]["zone_type"]) == ("stopped", "critical")
    assert last_state["stopped_since"] is not None


def _published(system: System) -> int:
    return _count(system, "SELECT count(*) FROM fleet.outbox WHERE published_at IS NOT NULL")


async def test_replaying_the_same_batch_adds_no_alert_and_no_event(system: System) -> None:
    messages = _stop_messages()
    async with running(system.settings(**ENV_FAST_RELAY)):
        await _publish(system.broker, messages)
        await _eventually(lambda: _alerts(system) == 1 and _pending(system) == 0)
        first = await _read_topics(system.broker)

        await _publish(system.broker, messages)  # redelivery of the very same messages
        await _eventually_committed(system.broker, 2 * len(messages))
        await asyncio.sleep(QUIET_S)  # time for a wrongly published duplicate to show up
        second = await _read_topics(system.broker)

    assert _alerts(system) == 1
    assert _count(system, "SELECT count(*) FROM telemetry.telemetry_points") == len(messages)
    assert _as_set(second) == _as_set(first)  # not one event more, and the same identifiers
    ids = [e["event_id"] for e in second[STATE_TOPIC]]
    assert len(ids) == len(set(ids))
    assert len(second[STATE_TOPIC]) == len(first[STATE_TOPIC])
    assert [e["alert_id"] for e in second[ALERT_TOPIC]] == [
        e["alert_id"] for e in first[ALERT_TOPIC]
    ]
    _validate(second)


async def _eventually_committed(broker: KafkaBroker, total: int) -> None:
    async with asyncio.timeout(WAIT_TIMEOUT_S):
        while await _committed_total(broker) < total:  # noqa: ASYNC110 - polls the broker
            await asyncio.sleep(POLL_INTERVAL_S)


async def test_a_processor_stopped_between_saving_and_publishing_publishes_on_restart(
    system: System,
) -> None:
    # First run: the relay cannot publish because another session holds its advisory lock (the
    # consumer wakes it after every batch and it flushes on shutdown, so a long interval is not
    # enough), so the events stay saved in the outbox when the process stops.
    with psycopg.connect(system.database.conninfo(), autocommit=True) as blocker:
        blocker.execute("SELECT pg_advisory_lock(%s)", (OUTBOX_RELAY_ADVISORY_LOCK_KEY,))
        async with running(
            system.settings(OUTBOX_RELAY_INTERVAL_S=NEVER_S, SWEEP_INTERVAL_S=NEVER_S)
        ):
            messages = _stop_messages()
            await _publish(system.broker, messages)
            await _eventually_committed(system.broker, len(messages))  # every point is saved
            assert _alerts(system) == 1
    saved = rows(system.database, "SELECT event_id FROM fleet.outbox ORDER BY seq")
    assert saved
    assert _pending(system) == len(saved)
    assert not any((await _read_topics(system.broker)).values())  # nothing reached Kafka

    async with running(system.settings(**ENV_FAST_RELAY)):  # the restart
        await _eventually(lambda: _pending(system) == 0)
        events = await _read_topics(system.broker)

    published = [e.get("event_id") or e["alert_id"] for t in events.values() for e in t]
    in_outbox = [str(r[0]) for r in rows(system.database, "SELECT event_id FROM fleet.outbox")]
    # The restart also sweeps: the vehicle's last reception is long past, so it goes offline and
    # that event joins the pending ones. Every saved event came out, with the same identifier.
    assert {str(row[0]) for row in saved} <= set(published)
    assert sorted(published) == sorted(in_outbox)  # and nothing is published twice or left out
    _validate(events)


async def test_a_vehicle_that_stops_reporting_goes_offline_through_the_sweeper(
    system: System,
) -> None:
    settings = system.settings(OUTBOX_RELAY_INTERVAL_S="0.1", SWEEP_INTERVAL_S="0.5")
    async with running(settings):
        # Its last reception (T0) is long past by the real clock: the first sweep marks it.
        await _publish(system.broker, [point_message(2, 0)])
        await _eventually(
            lambda: (
                rows(
                    system.database,
                    "SELECT status FROM fleet.vehicle_state WHERE vehicle_id = %s",
                    (uuid.UUID(int=2),),
                )
                == [("offline",)]
            )
        )
        await _eventually(lambda: _pending(system) == 0)
        events = await _read_topics(system.broker)

    assert [e["status"] for e in events[STATE_TOPIC]] == ["moving", "offline"]
    _validate(events)
