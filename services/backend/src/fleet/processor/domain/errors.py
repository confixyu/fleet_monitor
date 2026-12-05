"""Typed domain errors of the processor."""


class DomainError(Exception):
    """Base class of the processor domain errors."""


class StoreUnavailable(DomainError):
    """A store (history, state, outbox, zones) could not be reached: database down or timing out."""


# Stand in for the SQLSTATE of a `StoreRejected` that did not come from the database. Neither
# changes with a retry: the stored state is invalid, or the store holds a newer one than the
# aggregate that was loaded under lock.
INVALID_STORED_STATE = "invalid-state"
STATE_NOT_WRITTEN = "state-not-written"


class StoreRejected(DomainError):
    """The database refused the batch for good: retrying the same data cannot succeed.

    Carries only the SQLSTATE; the data itself never goes into an error (it may hold coordinates).
    """

    def __init__(self, sqlstate: str) -> None:
        super().__init__(f"store rejected the batch (SQLSTATE {sqlstate})")
        self.sqlstate = sqlstate


class StoreConflict(StoreRejected):
    """A unique (23505) or foreign key (23503) violation of the state, outbox or alerts.

    Unlike other class 22 and 23 errors it usually comes from a race (two consumers creating
    the same new vehicle during a rebalance, a zone reseeded under the batch), so the consumer
    retries it a bounded number of times before treating it as `StoreRejected`.
    """


class DeadLetterUnavailable(DomainError):
    """The dead-letter queue did not confirm a message (broker down or timing out)."""


class InconsistentTracking(DomainError):
    """A rule of the aggregate was broken. Only the domain raises it, and an error of it is a bug.

    A stored state that breaks the invariants, or a write the store refused, reaches the consumer
    as `StoreRejected` instead (`INVALID_STORED_STATE`, `STATE_NOT_WRITTEN`).
    """
