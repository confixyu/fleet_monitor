"""KafkaDeadLetterQueue: original bytes, the four headers, and no confirmation means unavailable."""

import asyncio
import hashlib
from typing import Any

import pytest
from aiokafka.errors import MessageSizeTooLargeError, RecordTooLargeError

from fleet.processor.application.ports import DeadLetter
from fleet.processor.domain.errors import DeadLetterUnavailable
from fleet.processor.infrastructure.kafka_dead_letter_queue import (
    TRUNCATED_VALUE_BYTES,
    KafkaDeadLetterQueue,
)
from tests.fakes.kafka_producer import FakeProducer

pytestmark = pytest.mark.unit

TOPIC = "telemetry.raw.dlq.v1"
TIMEOUT_S = 0.05
LETTER = DeadLetter(
    value=b'{"broken": true}', stage="deserialization", reason="vehicle_id:missing",
    partition=2, offset=41,
)  # fmt: skip


class RecordingProducer(FakeProducer):
    def __init__(self) -> None:
        super().__init__()
        self.sent: list[dict[str, Any]] = []

    async def send(self, topic: str, **kwargs: Any) -> asyncio.Future[Any]:
        self.sent.append({"topic": topic, **kwargs})
        return await super().send(topic, **kwargs)


def _queue(producer: FakeProducer) -> KafkaDeadLetterQueue:
    return KafkaDeadLetterQueue(producer, TOPIC, TIMEOUT_S)  # type: ignore[arg-type]


async def test_sends_the_original_bytes_with_the_four_headers_and_waits_for_the_broker() -> None:
    producer = RecordingProducer()
    sending = asyncio.create_task(_queue(producer).send(LETTER))
    await asyncio.sleep(0)
    assert not sending.done()  # not confirmed yet

    producer.confirm(0)
    await sending

    [sent] = producer.sent
    assert sent["topic"] == TOPIC
    assert sent["value"] == LETTER.value
    assert dict(sent["headers"]) == {
        "error.stage": b"deserialization",
        "error.reason": b"vehicle_id:missing",
        "original.partition": b"2",
        "original.offset": b"41",
    }


async def test_a_message_without_a_value_goes_as_empty_bytes_marked_as_a_tombstone() -> None:
    producer = RecordingProducer()
    sending = asyncio.create_task(
        _queue(producer).send(DeadLetter(None, "s", "empty message", 0, 0))
    )
    await asyncio.sleep(0)
    producer.confirm(0)
    await sending

    assert producer.sent[0]["value"] == b""
    assert dict(producer.sent[0]["headers"])["original.tombstone"] == b"true"


async def test_a_message_with_a_value_carries_neither_the_tombstone_nor_the_truncation_mark() -> (
    None
):
    producer = RecordingProducer()
    sending = asyncio.create_task(_queue(producer).send(LETTER))
    await asyncio.sleep(0)
    producer.confirm(0)
    await sending

    names = {name for name, _ in producer.sent[0]["headers"]}
    assert names.isdisjoint({"original.tombstone", "original.truncated", "original.sha256"})


class SizeLimitedProducer(RecordingProducer):
    """Rejects values over `limit` bytes the way the client (at `send`) or the broker (at the
    acknowledgement) do, and confirms the rest at once."""

    def __init__(self, limit: int, error: type[Exception], *, in_send: bool) -> None:
        super().__init__()
        self._limit = limit
        self._error = error
        self._in_send = in_send

    async def send(self, topic: str, **kwargs: Any) -> asyncio.Future[Any]:
        self.sent.append({"topic": topic, **kwargs})
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        if len(kwargs["value"]) <= self._limit:
            future.set_result(object())
        elif self._in_send:
            raise self._error()
        else:
            future.set_exception(self._error())
        return future


SIZE_ERRORS = [
    pytest.param(MessageSizeTooLargeError, True, id="client-side-in-send"),
    pytest.param(RecordTooLargeError, True, id="record-too-large-in-send"),
    pytest.param(MessageSizeTooLargeError, False, id="broker-side-in-acknowledgement"),
]
BIG = b"x" * (TRUNCATED_VALUE_BYTES * 2)


@pytest.mark.parametrize(("error", "in_send"), SIZE_ERRORS)
async def test_a_value_the_broker_refuses_for_size_goes_truncated_with_the_hash_of_the_original(
    error: type[Exception], in_send: bool
) -> None:
    producer = SizeLimitedProducer(TRUNCATED_VALUE_BYTES, error, in_send=in_send)
    letter = DeadLetter(BIG, "deserialization", "too big", partition=1, offset=7)

    await _queue(producer).send(letter)  # confirmed: it is final, not retried forever

    assert len(producer.sent) == 2
    final = producer.sent[-1]
    assert final["value"] == BIG[:TRUNCATED_VALUE_BYTES]
    headers = dict(final["headers"])
    assert headers["original.truncated"] == b"true"
    assert headers["original.sha256"] == hashlib.sha256(BIG).hexdigest().encode()
    assert headers["original.offset"] == b"7"


async def test_if_even_the_truncated_value_is_refused_only_the_headers_are_sent() -> None:
    producer = SizeLimitedProducer(0, MessageSizeTooLargeError, in_send=False)

    await _queue(producer).send(DeadLetter(BIG, "s", "too big", 0, 0))

    assert producer.sent[-1]["value"] == b""
    assert dict(producer.sent[-1]["headers"])["original.truncated"] == b"true"


async def test_a_value_within_the_limit_is_not_truncated() -> None:
    producer = SizeLimitedProducer(len(BIG), MessageSizeTooLargeError, in_send=True)

    await _queue(producer).send(DeadLetter(BIG, "s", "reason", 0, 0))

    assert len(producer.sent) == 1
    assert producer.sent[0]["value"] == BIG


async def test_a_broker_error_is_reported_as_unavailable() -> None:
    producer = RecordingProducer()
    sending = asyncio.create_task(_queue(producer).send(LETTER))
    await asyncio.sleep(0)
    producer.fail(0)

    with pytest.raises(DeadLetterUnavailable):
        await sending


async def test_no_confirmation_in_time_is_unavailable_and_leaves_no_pending_future() -> None:
    producer = RecordingProducer()

    with pytest.raises(DeadLetterUnavailable):
        await _queue(producer).send(LETTER)

    assert producer.acknowledgements[0].cancelled()
