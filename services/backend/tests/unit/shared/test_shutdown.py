"""ShutdownDeadline: one limit, counted from the stop signal, for the whole shutdown."""

import pytest

from fleet.shared.shutdown import ShutdownDeadline

pytestmark = pytest.mark.unit

TOTAL_S = 45.0


class FakeMonotonic:
    def __init__(self) -> None:
        self.now = 500.0

    def __call__(self) -> float:
        return self.now


def test_each_step_gets_its_own_cap_while_the_deadline_is_far() -> None:
    clock = FakeMonotonic()
    deadline = ShutdownDeadline(TOTAL_S, clock)
    deadline.begin()

    assert deadline.remaining(5.0) == 5.0
    assert deadline.remaining() == TOTAL_S


def test_the_time_already_spent_is_taken_from_every_later_step() -> None:
    clock = FakeMonotonic()
    deadline = ShutdownDeadline(TOTAL_S, clock)
    deadline.begin()

    clock.now += 42
    assert deadline.remaining(5.0) == pytest.approx(3.0)  # the deadline, not the cap, limits it

    clock.now += 10
    assert deadline.remaining(5.0) == 0.0  # never negative


def test_the_count_starts_at_the_first_begin_and_a_second_one_does_not_restart_it() -> None:
    clock = FakeMonotonic()
    deadline = ShutdownDeadline(TOTAL_S, clock)
    deadline.begin()
    clock.now += 10

    deadline.begin()

    assert deadline.remaining() == pytest.approx(TOTAL_S - 10)


def test_asking_before_begin_starts_the_count_instead_of_giving_unlimited_time() -> None:
    clock = FakeMonotonic()
    deadline = ShutdownDeadline(TOTAL_S, clock)

    assert deadline.remaining() == TOTAL_S
    clock.now += 20
    assert deadline.remaining() == pytest.approx(TOTAL_S - 20)
