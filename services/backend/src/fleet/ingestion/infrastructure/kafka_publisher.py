"""Publishes accepted points to Kafka and returns only after the broker confirmed them."""

import asyncio
from collections.abc import Sequence
from typing import Any

from aiokafka import AIOKafkaProducer
from aiokafka.errors import KafkaError

from fleet.ingestion.domain.errors import PublishUnavailable
from fleet.ingestion.domain.points import AcceptedTelemetryPoint
from fleet.ingestion.infrastructure.telemetry_point_mapper import TelemetryPointMapper
from fleet.shared.tracing import TRACEPARENT_HEADER, current_traceparent


class KafkaEventPublisher:
    """`acks=all` and idempotence are configured on the producer built by `bootstrap`."""

    def __init__(
        self,
        producer: AIOKafkaProducer,
        mapper: TelemetryPointMapper,
        topic: str,
        timeout_s: float,
    ) -> None:
        self._producer = producer
        self._mapper = mapper
        self._topic = topic
        self._timeout_s = timeout_s

    async def publish_many(self, points: Sequence[AcceptedTelemetryPoint]) -> None:
        """Send every point and wait for the broker to confirm all of them.

        Raises `PublishUnavailable` on timeout or broker error. That does NOT mean the batch was
        not published: some or all points may have reached the broker whose confirmation did not
        arrive. Retrying is safe because the consumer is idempotent (`event_id`, ON CONFLICT DO
        NOTHING); it can only produce duplicates in the topic, never in the history.
        """
        traceparent = current_traceparent()
        headers = [(TRACEPARENT_HEADER, traceparent.encode())] if traceparent else None
        messages = [self._mapper.to_message(point) for point in points]
        acknowledgements: list[asyncio.Future[Any]] = []
        try:
            async with asyncio.timeout(self._timeout_s):
                for m in messages:
                    sent = await self._producer.send(
                        self._topic, value=m.value, key=m.key, headers=headers
                    )
                    acknowledgements.append(sent)
                # Every outcome is collected, so no failed future is left unretrieved.
                outcomes = await asyncio.gather(*acknowledgements, return_exceptions=True)
            _raise_first_failure(outcomes)
        except (TimeoutError, KafkaError) as exc:
            _cancel_pending(acknowledgements)
            raise PublishUnavailable("event bus did not confirm the write") from exc


def _raise_first_failure(outcomes: Sequence[object]) -> None:
    for outcome in outcomes:
        if isinstance(outcome, BaseException):
            raise outcome


def _cancel_pending(acknowledgements: Sequence[asyncio.Future[Any]]) -> None:
    """Leave no acknowledgement future waiting or unretrieved once the publish is abandoned."""
    for future in acknowledgements:
        if not future.done():
            future.cancel()
        elif not future.cancelled():
            future.exception()  # marks a late failure as retrieved
