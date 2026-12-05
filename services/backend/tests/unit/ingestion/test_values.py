"""Value objects of the ingestion context."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from fleet.ingestion.domain.values import InvalidValue, ReceivedTime


@pytest.mark.unit
def test_received_time_is_normalised_to_utc() -> None:
    bogota = timezone(timedelta(hours=-5))
    moment = datetime(2026, 12, 5, 10, 0, tzinfo=bogota)

    received = ReceivedTime(moment)

    assert received.value == datetime(2026, 12, 5, 15, 0, tzinfo=UTC)
    assert received.value.utcoffset() == timedelta(0)


@pytest.mark.unit
def test_received_time_refuses_a_naive_datetime() -> None:
    with pytest.raises(InvalidValue):
        ReceivedTime(datetime(2026, 12, 5, 15, 0))  # noqa: DTZ001 - the point of the test
