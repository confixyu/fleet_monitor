"""InMemoryQuestionLimiter: sliding window per operator, bounded memory."""

import pytest

from fleet.agent.infrastructure.in_memory_question_limiter import InMemoryQuestionLimiter
from tests.fakes.clock import T0, FixedClock

pytestmark = pytest.mark.unit

WINDOW_S = 60.0


def test_an_operator_gets_its_budget_in_the_window_and_the_next_one_is_refused() -> None:
    limiter = InMemoryQuestionLimiter(FixedClock(T0), 3, WINDOW_S)

    assert [limiter.allow("a") for _ in range(4)] == [True, True, True, False]
    assert limiter.retry_after_s == 60


def test_operators_do_not_share_a_budget() -> None:
    limiter = InMemoryQuestionLimiter(FixedClock(T0), 1, WINDOW_S)

    assert (limiter.allow("a"), limiter.allow("b"), limiter.allow("a")) == (True, True, False)


def test_refused_questions_are_not_recorded_so_the_wait_does_not_grow() -> None:
    clock = FixedClock(T0)
    limiter = InMemoryQuestionLimiter(clock, 1, WINDOW_S)
    limiter.allow("a")
    clock.advance(59)
    assert limiter.allow("a") is False  # refused at second 59 ...
    clock.advance(1)

    assert limiter.allow("a") is True  # ... and still free at second 60 after the first


def test_the_number_of_tracked_operators_is_bounded_and_the_oldest_is_forgotten() -> None:
    limiter = InMemoryQuestionLimiter(FixedClock(T0), 1, WINDOW_S, max_tracked=2)
    limiter.allow("a")
    limiter.allow("b")
    limiter.allow("c")

    assert limiter.tracked() == 2
    assert limiter.allow("a") is True  # forgotten, so it starts again
