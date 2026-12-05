"""In-memory dead-letter queue for tests: records what it confirmed, can be made to fail."""

from fleet.processor.application.ports import DeadLetter
from fleet.processor.domain.errors import DeadLetterUnavailable


class InMemoryDeadLetterQueue:
    def __init__(self, failures: int = 0) -> None:
        self.letters: list[DeadLetter] = []
        self.calls = 0
        self._failures = failures

    def fail_next(self, times: int) -> None:
        self._failures = times

    async def send(self, letter: DeadLetter) -> None:
        self.calls += 1
        if self._failures > 0:
            self._failures -= 1
            raise DeadLetterUnavailable("dead-letter queue did not confirm")
        self.letters.append(letter)
