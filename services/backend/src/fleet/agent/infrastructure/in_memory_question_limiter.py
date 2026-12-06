"""Questions per operator in a sliding window, in memory (control A3).

The limit lives in each process (one instance of the agent, as accepted in the design); the number
of tracked operators is bounded: when full, the oldest one is forgotten. Refused questions are not
recorded, so hammering does not extend the wait.
"""

from collections import OrderedDict, deque

from fleet.shared.clock import Clock

DEFAULT_MAX_TRACKED = 10_000


class InMemoryQuestionLimiter:
    def __init__(
        self,
        clock: Clock,
        max_questions: int,
        window_s: float,
        max_tracked: int = DEFAULT_MAX_TRACKED,
    ) -> None:
        self._clock = clock
        self._max_questions = max_questions
        self._window_s = window_s
        self._max_tracked = max_tracked
        self._asked: OrderedDict[str, deque[float]] = OrderedDict()

    @property
    def retry_after_s(self) -> int:
        return int(self._window_s)

    def tracked(self) -> int:
        return len(self._asked)

    def allow(self, operator_id: str) -> bool:
        """Record a question of `operator_id`; False when it already used its budget."""
        now = self._clock.now().timestamp()
        asked = self._asked.get(operator_id)
        if asked is None:
            asked = deque()
            self._asked[operator_id] = asked
            while len(self._asked) > self._max_tracked:
                self._asked.popitem(last=False)
        while asked and asked[0] <= now - self._window_s:
            asked.popleft()
        if len(asked) >= self._max_questions:
            return False
        asked.append(now)
        return True
