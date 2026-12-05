"""PostgisZoneLocator against a real PostGIS database with the `processor_rw` role."""

import uuid
from collections.abc import AsyncIterator

import asyncpg
import pytest

from fleet.processor.domain.errors import StoreUnavailable
from fleet.processor.domain.values import GeoPoint, ZoneId, ZoneRef, ZoneType
from fleet.processor.infrastructure.postgis_zone_locator import PostgisZoneLocator
from tests.integration.conftest import TestDatabase
from tests.integration.tracking_tools import (
    QUERY_TIMEOUT_S,
    ZONE_HALF_SIDE_DEG,
    insert_zone,
    processor_pool,
)
from tests.support.tracking import HERE

pytestmark = pytest.mark.integration

PORT = ZoneRef(ZoneId(uuid.UUID(int=201)), "Port", ZoneType.CRITICAL)
FENCE = ZoneRef(ZoneId(uuid.UUID(int=202)), "Fence", ZoneType.RESTRICTED)
FAR_DEPOT = ZoneRef(ZoneId(uuid.UUID(int=203)), "Far depot", ZoneType.DEPOT)
# The port spans -0.005..0.005 degrees of latitude around HERE and the fence 0.001..0.011: they
# overlap between 0.001 and 0.005.
FENCE_SHIFT_DEG = 0.006


@pytest.fixture
async def pool(database: TestDatabase) -> AsyncIterator[asyncpg.Pool]:
    async with processor_pool(database, vehicles=1) as connection_pool:
        insert_zone(database, PORT, (HERE.lat, HERE.lon))
        insert_zone(database, FENCE, (HERE.lat + FENCE_SHIFT_DEG, HERE.lon))
        insert_zone(database, FAR_DEPOT, (HERE.lat + 1.0, HERE.lon))
        yield connection_pool


def _at(lat_offset: float, lon_offset: float = 0.0) -> GeoPoint:
    return GeoPoint(HERE.lat + lat_offset, HERE.lon + lon_offset)


async def test_a_position_inside_one_zone_gets_that_zone(pool: asyncpg.Pool) -> None:
    locator = PostgisZoneLocator(pool, QUERY_TIMEOUT_S)

    found = await locator.locate_many([_at(-0.003)])

    assert [list(zones) for zones in found] == [[PORT]]


async def test_an_overlap_returns_every_candidate_and_leaves_the_choice_to_the_domain(
    pool: asyncpg.Pool,
) -> None:
    locator = PostgisZoneLocator(pool, QUERY_TIMEOUT_S)

    (found,) = await locator.locate_many([_at(0.0045)])

    assert set(found) == {PORT, FENCE}
    assert ZoneRef.most_severe(found) == PORT  # the severity rule is the domain's


async def test_a_position_outside_every_zone_gets_none(pool: asyncpg.Pool) -> None:
    locator = PostgisZoneLocator(pool, QUERY_TIMEOUT_S)

    found = await locator.locate_many([_at(-0.5)])

    assert [list(zones) for zones in found] == [[]]


async def test_a_batch_is_answered_in_the_order_of_the_positions(pool: asyncpg.Pool) -> None:
    locator = PostgisZoneLocator(pool, QUERY_TIMEOUT_S)
    positions = [_at(-0.5), _at(-0.003), _at(0.0045), _at(0.0075), _at(-0.003)]

    found = await locator.locate_many(positions)

    assert [set(zones) for zones in found] == [set(), {PORT}, {PORT, FENCE}, {FENCE}, {PORT}]


async def test_a_position_on_the_edge_of_a_zone_is_covered(pool: asyncpg.Pool) -> None:
    locator = PostgisZoneLocator(pool, QUERY_TIMEOUT_S)

    found = await locator.locate_many([_at(0.0, ZONE_HALF_SIDE_DEG)])

    assert [list(zones) for zones in found] == [[PORT]]


async def test_an_empty_batch_needs_no_answer(pool: asyncpg.Pool) -> None:
    assert await PostgisZoneLocator(pool, QUERY_TIMEOUT_S).locate_many([]) == []


async def test_an_unreachable_database_is_reported_as_unavailable(pool: asyncpg.Pool) -> None:
    locator = PostgisZoneLocator(pool, QUERY_TIMEOUT_S)
    await pool.close()

    with pytest.raises(StoreUnavailable):
        await locator.locate_many([_at(0.0)])
