"""`FeedConsumer`: Kafka messages reach the feed; bad, repeated and late ones are harmless."""

import asyncio
import logging
import uuid
from collections.abc import Callable

import pytest
from aiokafka.errors import KafkaError

from fleet.fleet_api.application.live_fleet_feed import LiveFleetFeed, Subscription
from fleet.fleet_api.domain.values import AlertView, VehicleView
from fleet.fleet_api.interfaces.kafka.feed_consumer import (
    ALERT_KIND,
    STATE_KIND,
    FeedConsumer,
    FeedConsumerConfig,
)
from fleet.shared.clock import SystemClock
from fleet.shared.resilience import BackoffPolicy
from tests.fakes.feed_kafka_client import ALERT_TOPIC, STATE_TOPIC, FakeFeedClient
from tests.support.feed_messages import alert_message, state_message

pytestmark = pytest.mark.unit

WAIT_S = 3.0
CONFIG = FeedConsumerConfig(
    max_records=500, timeout_ms=10, retry_backoff=BackoffPolicy(base_s=0.001, max_s=0.002)
)


class Harness:
    def __init__(self) -> None:
        self.client = FakeFeedClient()
        self.feed = LiveFleetFeed(SystemClock(), 0.01, 1000, 50)
        self.subscription: Subscription = self.feed.subscribe()
        self.stop = asyncio.Event()
        self.consumer = FeedConsumer(
            self.client,
            self.feed,
            {STATE_TOPIC: STATE_KIND, ALERT_TOPIC: ALERT_KIND},
            CONFIG,
            self.stop,
        )

    async def run_until(self, done: Callable[[], bool]) -> None:
        task = asyncio.create_task(self.consumer.run())
        try:
            async with asyncio.timeout(WAIT_S):
                while not done():  # noqa: ASYNC110 - polls plain in-memory state
                    await asyncio.sleep(0.005)
        finally:
            self.stop.set()
            await asyncio.wait_for(task, WAIT_S)

    async def collect(self, wanted_vehicles: int, wanted_alerts: int) -> tuple[list, list]:  # type: ignore[type-arg]
        vehicles: list = []  # type: ignore[type-arg]
        alerts: list = []  # type: ignore[type-arg]

        def done() -> bool:
            batch = self.subscription.poll()
            vehicles.extend(batch.vehicles)
            alerts.extend(batch.alerts)
            return len(vehicles) >= wanted_vehicles and len(alerts) >= wanted_alerts

        await self.run_until(done)
        return vehicles, alerts


async def test_states_and_alerts_from_both_topics_reach_the_feed() -> None:
    harness = Harness()
    harness.client.queue(STATE_TOPIC, state_message(1), state_message(2))
    harness.client.queue(ALERT_TOPIC, alert_message(1))

    vehicles, alerts = await harness.collect(2, 1)

    assert {v.plate for v in vehicles} == {"ABC001", "ABC002"}
    assert vehicles[0].zone is not None
    assert vehicles[0].zone.zone_type == "critical"
    assert [a.id for a in alerts] == [uuid.UUID(int=10_001)]
    assert alerts[0].message.startswith("Vehicle ABC001")


async def test_a_duplicate_message_is_applied_once() -> None:
    harness = Harness()
    harness.client.queue(STATE_TOPIC, state_message(1, event=5), state_message(1, event=5))
    harness.client.queue(ALERT_TOPIC, alert_message(1), alert_message(1))
    harness.client.queue(STATE_TOPIC, state_message(2))

    vehicles, alerts = await harness.collect(2, 1)

    assert sorted(v.plate for v in vehicles) == ["ABC001", "ABC002"]
    assert len(alerts) == 1


async def test_a_late_message_does_not_replace_a_newer_state() -> None:
    harness = Harness()
    harness.client.queue(STATE_TOPIC, state_message(1, seconds=60), state_message(1, seconds=10))

    vehicles, _ = await harness.collect(1, 0)

    assert len(vehicles) == 1
    assert vehicles[0].last_seen_at.second == 0
    assert vehicles[0].last_seen_at.minute == 1


@pytest.mark.parametrize(
    "bad",
    [
        None,
        b"not json",
        b"{}",
        state_message(1, status="flying"),
        state_message(1, position={"lat": 400, "lon": 0}),
        state_message(1, last_seen_at="2026-12-05T15:00:00"),  # no timezone
    ],
    ids=["tombstone", "not-json", "empty", "bad-status", "bad-latitude", "naive-date"],
)
async def test_an_invalid_message_is_skipped_and_the_next_one_is_processed(
    bad: bytes | None, caplog: pytest.LogCaptureFixture
) -> None:
    harness = Harness()
    harness.client.queue(STATE_TOPIC, bad, state_message(2))
    caplog.set_level(logging.WARNING)

    vehicles, _ = await harness.collect(1, 0)

    assert [v.plate for v in vehicles] == ["ABC002"]
    skipped = [r for r in caplog.records if r.getMessage() == "feed_message_invalid"]
    assert len(skipped) == 1
    assert "4.6533" not in caplog.text  # D5: no coordinates in the log


async def test_a_kafka_error_is_retried_and_the_loop_goes_on() -> None:
    harness = Harness()
    harness.client.fail_next_poll(KafkaError())
    harness.client.queue(STATE_TOPIC, state_message(1))

    vehicles, _ = await harness.collect(1, 0)

    assert len(vehicles) == 1


async def test_a_message_of_another_topic_is_ignored() -> None:
    harness = Harness()
    harness.client.queue("something.else.v1", state_message(1))
    harness.client.queue(STATE_TOPIC, state_message(2))

    vehicles, _ = await harness.collect(1, 0)

    assert [v.plate for v in vehicles] == ["ABC002"]


class RecordingSink:
    """A `FeedSink` that only records what the consumer hands over."""

    def __init__(self) -> None:
        self.states: list[uuid.UUID] = []
        self.alerts: list[uuid.UUID] = []

    def vehicle_changed(self, event_id: uuid.UUID, view: VehicleView) -> bool:
        self.states.append(event_id)
        return True

    def alert_raised(self, alert_id: uuid.UUID, view: AlertView) -> bool:
        self.alerts.append(alert_id)
        return True


async def test_the_consumer_works_with_any_feed_sink() -> None:
    client = FakeFeedClient()
    sink = RecordingSink()
    stop = asyncio.Event()
    consumer = FeedConsumer(
        client, sink, {STATE_TOPIC: STATE_KIND, ALERT_TOPIC: ALERT_KIND}, CONFIG, stop
    )
    client.queue(STATE_TOPIC, state_message(1, event=5))
    client.queue(ALERT_TOPIC, alert_message(1))
    task = asyncio.create_task(consumer.run())
    try:
        async with asyncio.timeout(WAIT_S):
            while not (sink.states and sink.alerts):  # noqa: ASYNC110 - plain in-memory state
                await asyncio.sleep(0.005)
    finally:
        stop.set()
        await asyncio.wait_for(task, WAIT_S)

    assert sink.states == [uuid.UUID(int=5)]
    assert sink.alerts == [uuid.UUID(int=10_001)]
