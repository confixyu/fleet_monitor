"""Login attempts per client address, in memory (ADR-017 section 5, control B8).

Sliding window: an address may try `max_attempts` times in any `window_s`. Refused attempts are
not recorded, so hammering a locked address does not extend its lock. The limits live in each
process (SECURITY.md accepts that for one instance), and the number of tracked addresses is
bounded: when full, the oldest one is forgotten.
"""

from collections import OrderedDict, deque

from fleet.shared.clock import Clock


class LoginRateLimiter:
    def __init__(
        self, clock: Clock, max_attempts: int, window_s: float, max_tracked: int = 10_000
    ) -> None:
        self._clock = clock
        self._max_attempts = max_attempts
        self._window_s = window_s
        self._max_tracked = max_tracked
        self._attempts: OrderedDict[str, deque[float]] = OrderedDict()

    @property
    def retry_after_s(self) -> int:
        return int(self._window_s)

    def tracked(self) -> int:
        return len(self._attempts)

    def allow(self, key: str) -> bool:
        """Record an attempt of `key`; False when it already used its budget in the window."""
        now = self._clock.now().timestamp()
        attempts = self._attempts.get(key)
        if attempts is None:
            attempts = deque()
            self._attempts[key] = attempts
            while len(self._attempts) > self._max_tracked:
                self._attempts.popitem(last=False)
        while attempts and attempts[0] <= now - self._window_s:
            attempts.popleft()
        if len(attempts) >= self._max_attempts:
            return False
        attempts.append(now)
        return True
