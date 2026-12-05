"""StopDetectionRules at the exact edge of each threshold (strict or inclusive, as specified)."""

import pytest

from fleet.processor.domain.stop_rules import StopDetectionRules
from tests.support.tracking import HERE, make_point

pytestmark = pytest.mark.unit


def test_a_point_exactly_at_the_candidate_radius_is_outside_it() -> None:
    point = make_point(0, speed=1.0, offset_m=30.0)
    radius = HERE.distance_to(point.position)

    assert not StopDetectionRules(radius_m=radius).stays_in_candidate(HERE, point)
    assert StopDetectionRules(radius_m=radius + 0.001).stays_in_candidate(HERE, point)


def test_a_point_exactly_at_the_exit_radius_does_not_end_the_stop() -> None:
    point = make_point(0, speed=1.0, offset_m=50.0)
    radius = HERE.distance_to(point.position)

    assert not StopDetectionRules(exit_radius_m=radius).is_exit(HERE, point)
    assert StopDetectionRules(exit_radius_m=radius - 0.001).is_exit(HERE, point)


def test_exactly_the_entry_speed_is_not_slow_and_exactly_the_exit_speed_ends_the_stop() -> None:
    rules = StopDetectionRules()

    assert not rules.is_slow(make_point(0, speed=3.0))
    assert rules.is_slow(make_point(0, speed=2.99))
    assert rules.is_exit(HERE, make_point(0, speed=5.0))
    assert not rules.is_exit(HERE, make_point(0, speed=4.99))


def test_exactly_the_minimum_time_is_not_enough() -> None:
    rules = StopDetectionRules()

    assert not rules.is_long_enough(60.0)
    assert rules.is_long_enough(60.001)
