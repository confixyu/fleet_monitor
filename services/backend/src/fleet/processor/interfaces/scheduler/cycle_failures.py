"""What the periodic loops share when one of their cycles fails (design decision 9)."""

import logging

from fleet.processor.domain.errors import DomainError, StoreRejected
from fleet.shared.logging import log_event
from fleet.shared.resilience import BackoffPolicy, backoff_delay


class CycleFailures:
    """Counts consecutive failed cycles and says how long to wait before the next one."""

    def __init__(self, policy: BackoffPolicy) -> None:
        self._policy = policy
        self.consecutive = 0

    def failed(self) -> float:
        """Record a failure; the delay grows with each one in a row, up to the policy maximum."""
        self.consecutive += 1
        return backoff_delay(self._policy, self.consecutive)

    def recovered(self) -> None:
        self.consecutive = 0


def log_cycle_failure(
    logger: logging.Logger, event: str, error: Exception, retry_in_s: float, consecutive: int
) -> None:
    """One line per failed cycle: error type, SQLSTATE if any, and when it tries again.

    A typed domain error (database down, Kafka not confirming) is expected and a warning; any
    other is a bug or a misconfiguration and an error. Never the message or the data: the
    message of a driver error can quote a row.
    """
    fields: dict[str, object] = {}
    if isinstance(error, StoreRejected):
        fields["sqlstate"] = error.sqlstate
    log_event(
        logger,
        event,
        level=logging.WARNING if isinstance(error, DomainError) else logging.ERROR,
        error_type=type(error).__name__,
        retry_in_s=round(retry_in_s, 2),
        consecutive_failures=consecutive,
        **fields,
    )
