"""Finds the zones that cover each position with one PostGIS query per batch (decision 5)."""

from collections import defaultdict
from collections.abc import Sequence

import asyncpg

from fleet.processor.domain.values import GeoPoint, ZoneId, ZoneRef, ZoneType
from fleet.processor.infrastructure.postgres_errors import translate_database_errors

# `ST_Covers` (not `ST_Contains`) counts a position on the edge as inside, and uses the GiST index.
# `idx` is the 1-based position in the batch, so the answer keeps its order.
_LOCATE = """
SELECT p.idx, z.id, z.name, z.zone_type
FROM unnest($1::float8[], $2::float8[]) WITH ORDINALITY AS p(lon, lat, idx)
JOIN fleet.zones z
  ON ST_Covers(z.area, ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326)::geography)
"""


class PostgisZoneLocator:
    """Returns every zone covering a position: which one wins is a domain rule (`ZoneRef`)."""

    def __init__(self, pool: asyncpg.Pool, timeout_s: float) -> None:
        self._pool = pool
        self._timeout_s = timeout_s

    async def locate_many(self, positions: Sequence[GeoPoint]) -> list[Sequence[ZoneRef]]:
        if not positions:
            return []
        with translate_database_errors():
            async with self._pool.acquire(timeout=self._timeout_s) as connection:
                records = await connection.fetch(
                    _LOCATE,
                    [p.lon for p in positions],
                    [p.lat for p in positions],
                    timeout=self._timeout_s,
                )
        found: defaultdict[int, list[ZoneRef]] = defaultdict(list)
        for record in records:
            zone = ZoneRef(ZoneId(record["id"]), record["name"], ZoneType(record["zone_type"]))
            found[record["idx"]].append(zone)
        return [found[index] for index in range(1, len(positions) + 1)]
