"""Writes the publishable domain events to `fleet.outbox` in the open transaction (decision 6)."""

import json
from collections.abc import Sequence

from fleet.processor.domain.events import DomainEvent
from fleet.processor.infrastructure.postgres_errors import (
    DatabaseConnection,
    translate_database_errors,
)
from fleet.processor.infrastructure.tracking_event_mappers import TrackingEventMapper

# `WITH ORDINALITY ... ORDER BY` keeps the order of the events in `seq`, which is the order the
# relay publishes them (per-vehicle order). A repeated `event_id` (a reprocessed batch derives
# the same ones) is skipped, also inside one statement.
_INSERT = """
INSERT INTO fleet.outbox (event_id, topic, partition_key, payload)
SELECT o.event_id, o.topic, o.partition_key, o.payload::jsonb
FROM unnest($1::uuid[], $2::text[], $3::uuid[], $4::text[])
     WITH ORDINALITY AS o(event_id, topic, partition_key, payload, position)
ORDER BY o.position
ON CONFLICT (event_id) DO NOTHING
"""


class PostgresDomainEventOutbox:
    def __init__(
        self, connection: DatabaseConnection, mapper: TrackingEventMapper, timeout_s: float
    ) -> None:
        self._connection = connection
        self._mapper = mapper
        self._timeout_s = timeout_s

    async def add_many(self, events: Sequence[DomainEvent]) -> None:
        records = [r for r in map(self._mapper.to_record, events) if r is not None]
        if not records:
            return
        with translate_database_errors():
            await self._connection.execute(
                _INSERT,
                [r.event_id for r in records],
                [r.topic for r in records],
                [r.partition_key for r in records],
                [json.dumps(r.payload) for r in records],
                timeout=self._timeout_s,
            )
