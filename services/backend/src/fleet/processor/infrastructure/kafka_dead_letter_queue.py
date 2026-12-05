"""Dead-letter queue on Kafka: the original bytes plus headers that say why (design decision 8)."""

import asyncio
import hashlib
import logging
from collections.abc import Iterator

from aiokafka import AIOKafkaProducer
from aiokafka.errors import KafkaError, MessageSizeTooLargeError, RecordTooLargeError

from fleet.processor.application.ports import DeadLetter
from fleet.processor.domain.errors import DeadLetterUnavailable
from fleet.shared.logging import log_event

logger = logging.getLogger(__name__)

# What of a value the broker refuses for its size is kept: half of the 1 MB message limit of the
# producer and of the topic, so the headers (reason, hash, offsets) fit with plenty of margin.
TRUNCATED_VALUE_BYTES = 512 * 1024
# Refused for the message itself, not for the state of the broker: retrying cannot succeed.
_SIZE_ERRORS = (MessageSizeTooLargeError, RecordTooLargeError)


class KafkaDeadLetterQueue:
    """Returns only when the broker confirmed the message (the producer runs with `acks=all`).

    A value the broker refuses for its size is not retried: the queue sends it truncated, then
    (if even that is refused) with no value, always with the hash of the original, so the message
    is accounted for and the partition does not stay held by something no retry can fix.
    """

    def __init__(self, producer: AIOKafkaProducer, topic: str, timeout_s: float) -> None:
        self._producer = producer
        self._topic = topic
        self._timeout_s = timeout_s

    async def send(self, letter: DeadLetter) -> None:
        headers = [
            ("error.stage", letter.stage.encode()),
            ("error.reason", letter.reason.encode()),
            ("original.partition", str(letter.partition).encode()),
            ("original.offset", str(letter.offset).encode()),
        ]
        # A producer needs a key or a value: an empty message (a tombstone) goes as empty bytes,
        # marked so that it can be told apart from one whose value was dropped for its size.
        if letter.value is None:
            await self._publish(b"", [*headers, ("original.tombstone", b"true")], letter)
            return
        for value, extra in _candidates(letter.value):
            try:
                await self._publish(value, [*headers, *extra], letter)
            except _SizeRefused:
                continue
            return

    async def _publish(
        self, value: bytes, headers: list[tuple[str, bytes]], letter: DeadLetter
    ) -> None:
        try:
            # The timeout cancels the wait for the acknowledgement too, so none is left pending.
            async with asyncio.timeout(self._timeout_s):
                acknowledgement = await self._producer.send(
                    self._topic, value=value, headers=headers
                )
                await acknowledgement
        except _SIZE_ERRORS as exc:
            if value:
                raise _SizeRefused from exc
            raise self._unavailable(exc, letter) from exc
        except (TimeoutError, KafkaError) as exc:
            raise self._unavailable(exc, letter) from exc

    @staticmethod
    def _unavailable(exc: BaseException, letter: DeadLetter) -> DeadLetterUnavailable:
        log_event(
            logger,
            "dead_letter_publish_failed",
            level=logging.WARNING,
            error_type=type(exc).__name__,
            partition=letter.partition,
            offset=letter.offset,
        )
        return DeadLetterUnavailable("the dead-letter queue did not confirm")


class _SizeRefused(Exception):  # noqa: N818 - control flow inside this module
    """The broker refused this value for its size: try the next, smaller candidate."""


def _candidates(value: bytes) -> Iterator[tuple[bytes, list[tuple[str, bytes]]]]:
    """The original first; then the truncated value and the empty one, with the original's hash."""
    yield value, []
    marks = [
        ("original.truncated", b"true"),
        ("original.sha256", hashlib.sha256(value).hexdigest().encode()),
    ]
    yield value[:TRUNCATED_VALUE_BYTES], marks
    yield b"", marks
