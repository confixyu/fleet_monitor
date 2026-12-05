"""Typed domain errors of the processor."""


class DomainError(Exception):
    """Base class of the processor domain errors."""


class HistoryUnavailable(DomainError):
    """The telemetry history could not be written (database down or timing out)."""


class HistoryRejected(DomainError):
    """The database refused the batch for good: retrying the same data cannot succeed.

    Carries only the SQLSTATE; the data itself never goes into an error (it may hold coordinates).
    """

    def __init__(self, sqlstate: str) -> None:
        super().__init__(f"history rejected the batch (SQLSTATE {sqlstate})")
        self.sqlstate = sqlstate
