"""Typed domain errors; `interfaces` translates them to HTTP."""

from collections.abc import Sequence

from fleet.ingestion.domain.points import RejectedPoint


class DomainError(Exception):
    """Base class of the ingestion domain errors."""


class AllPointsRejected(DomainError):
    """Every point of a batch failed validation, so nothing was published."""

    def __init__(self, rejected: Sequence[RejectedPoint]) -> None:
        super().__init__("all points were rejected")
        self.rejected = tuple(rejected)


class PublishUnavailable(DomainError):
    """The event bus did not confirm the write in time."""
