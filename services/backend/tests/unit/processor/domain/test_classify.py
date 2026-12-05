"""classify(): late, deferred or live, from the event time and the reception delay."""

from datetime import timedelta

import pytest

from fleet.processor.domain.classification import PointClass, classify
from fleet.processor.domain.values import EventTime
from tests.support.tracking import T0, make_point

pytestmark = pytest.mark.unit

THRESHOLD = timedelta(seconds=120)


def test_a_point_older_than_last_seen_is_late() -> None:
    point = make_point(seconds=0)

    assert classify(point, EventTime(T0 + timedelta(minutes=5)), THRESHOLD) is PointClass.LATE


def test_a_point_equal_to_last_seen_is_late() -> None:
    point = make_point(seconds=30)

    assert classify(point, EventTime(T0 + timedelta(seconds=30)), THRESHOLD) is PointClass.LATE


def test_a_new_point_received_within_the_threshold_is_live() -> None:
    point = make_point(seconds=30, delay_s=120)  # exactly 120 s is still live

    assert classify(point, EventTime(T0), THRESHOLD) is PointClass.LIVE


def test_a_new_point_received_after_the_threshold_is_deferred() -> None:
    point = make_point(seconds=30, delay_s=121)

    assert classify(point, EventTime(T0), THRESHOLD) is PointClass.DEFERRED


def test_the_first_point_of_a_vehicle_is_never_late() -> None:
    assert classify(make_point(), None, THRESHOLD) is PointClass.LIVE
    assert classify(make_point(delay_s=600), None, THRESHOLD) is PointClass.DEFERRED
