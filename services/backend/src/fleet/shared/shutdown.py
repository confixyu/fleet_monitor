"""One deadline for the whole shutdown, counted from the stop signal (AUD-001).

Every step of the shutdown (finishing the workers, the last publication, each closure) has its own
cap, but their sum is what Compose's `stop_grace_period` has to cover. A single deadline keeps the
total bounded even if every step takes its whole cap: a later step gets what is left, never more
than its own cap.
"""

import time
from collections.abc import Callable


class ShutdownDeadline:
    def __init__(self, total_s: float, monotonic: Callable[[], float] = time.monotonic) -> None:
        self._total_s = total_s
        self._monotonic = monotonic
        self._started_at: float | None = None

    def begin(self) -> None:
        """Start the count at the stop signal. Later calls do not restart it."""
        self._start()

    def _start(self) -> float:
        if self._started_at is None:
            self._started_at = self._monotonic()
        return self._started_at

    def remaining(self, cap_s: float | None = None) -> float:
        """Seconds left until the deadline, at most `cap_s`, never negative.

        Asking before `begin` starts the count: a shutdown never has unlimited time.
        """
        left_s = max(self._total_s - (self._monotonic() - self._start()), 0.0)
        return left_s if cap_s is None else min(cap_s, left_s)
