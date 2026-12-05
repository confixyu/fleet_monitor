"""The processor refuses to start when a configured topic does not exist (review M10)."""

import pytest
from aiokafka.errors import KafkaConnectionError, UnknownTopicOrPartitionError

from fleet.processor.bootstrap import _ensure_topics_exist
from fleet.shared.config import ConfigurationError

pytestmark = pytest.mark.unit


class FakeBroker:
    """Answers like the metadata of the producer: partitions of a topic, or the unknown error."""

    def __init__(self, existing: set[str], down: bool = False) -> None:
        self.existing = existing
        self.down = down
        self.asked: list[str] = []

    async def partitions_for(self, topic: str) -> set[int]:
        self.asked.append(topic)
        if self.down:
            raise KafkaConnectionError("broker down")
        if topic not in self.existing:
            raise UnknownTopicOrPartitionError()
        return {0, 1}


TOPICS = ["telemetry.raw.v1", "vehicle.state-changed.v1", "alerts.v1", "telemetry.raw.dlq.v1"]


async def test_startup_goes_on_when_every_topic_exists() -> None:
    broker = FakeBroker(set(TOPICS))

    await _ensure_topics_exist(broker, TOPICS)

    assert sorted(broker.asked) == sorted(TOPICS)


async def test_startup_fails_naming_every_missing_topic() -> None:
    broker = FakeBroker({"telemetry.raw.v1", "alerts.v1"})

    with pytest.raises(ConfigurationError) as raised:
        await _ensure_topics_exist(broker, TOPICS)

    assert "vehicle.state-changed.v1" in str(raised.value)
    assert "telemetry.raw.dlq.v1" in str(raised.value)
    assert "alerts.v1" not in str(raised.value)


async def test_a_broker_that_is_down_is_not_reported_as_a_missing_topic() -> None:
    with pytest.raises(KafkaConnectionError):
        await _ensure_topics_exist(FakeBroker(set(TOPICS), down=True), TOPICS)
