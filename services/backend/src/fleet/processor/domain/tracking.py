"""The `VehicleTracking` aggregate: current state, stops and alerts of one vehicle.

Every business rule of a new point lives here (invariants I1-I6, `domain-design.md` §3.2); use
cases only load, call and save. No clock is read: every instant comes in as an argument. The
state is private: it changes only through `apply` and `sweep`, and a stored aggregate comes back
only through `restore`, which checks it.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any

from fleet.processor.domain.alert_policy import AlertPolicy
from fleet.processor.domain.classification import PointClass, classify, is_live
from fleet.processor.domain.errors import InconsistentTracking
from fleet.processor.domain.events import (
    DomainEvent,
    StopEnded,
    StopStarted,
    VehicleStateChanged,
)
from fleet.processor.domain.points import TelemetryPoint
from fleet.processor.domain.stop_rules import StopDetectionRules
from fleet.processor.domain.values import (
    AlertType,
    EventTime,
    GeoPoint,
    InvalidValue,
    Plate,
    ReceivedTime,
    StateEventId,
    StopId,
    VehicleId,
    VehicleStatus,
    ZoneRef,
)


@dataclass(frozen=True, slots=True)
class TrackingConfig:
    rules: StopDetectionRules
    live_threshold: timedelta
    offline_after: timedelta

    def __post_init__(self) -> None:
        if self.live_threshold <= timedelta(0):
            raise InvalidValue("the live threshold must be positive")
        # A vehicle that went silent while its last point still counted as live would be offline
        # and alert-eligible at once: the two windows must not overlap.
        if self.offline_after <= self.live_threshold:
            raise InvalidValue("offline_after must be longer than the live threshold")


@dataclass(frozen=True, slots=True)
class StopCandidate:
    """Slow since `since` around `anchor`; becomes a stop once it lasts long enough (I5)."""

    anchor: GeoPoint
    since: EventTime


@dataclass(frozen=True, slots=True)
class OpenStop:
    id: StopId
    anchor: GeoPoint
    started_at: EventTime
    zone: ZoneRef | None
    raised: frozenset[AlertType] = field(default_factory=frozenset)  # I3: one alert per type


@dataclass(frozen=True, slots=True)
class Observation:
    """What the last applied point told about the vehicle (all of it known together)."""

    status: VehicleStatus
    location: GeoPoint
    seen_at: EventTime
    received_at: ReceivedTime
    speed_kmh: float | None
    zone: ZoneRef | None


@dataclass(frozen=True, slots=True)
class ApplyOutcome:
    """How a point was classified and the events it produced (none when it was late)."""

    kind: PointClass
    events: list[DomainEvent]

    @property
    def applied(self) -> bool:
        return self.kind is not PointClass.LATE


def _check_invariants(
    observation: Observation, candidate: StopCandidate | None, stop: OpenStop | None
) -> None:
    status = observation.status
    if status is VehicleStatus.STOPPED and stop is None:
        raise InconsistentTracking("a stopped vehicle needs an open stop")
    if status is VehicleStatus.MOVING and stop is not None:
        raise InconsistentTracking("a moving vehicle cannot have an open stop")
    if candidate is not None and stop is not None:
        raise InconsistentTracking("a stop candidate and an open stop cannot coexist")
    seen = observation.seen_at.value
    if (stop is not None and stop.started_at.value > seen) or (
        candidate is not None and candidate.since.value > seen
    ):
        raise InconsistentTracking("a stop cannot start after the last point seen")


class VehicleTracking:
    """Current state of one vehicle. Identity: `vehicle_id`."""

    __slots__ = (
        "_candidate",
        "_observation",
        "_open_stop",
        "_plate",
        "_vehicle_id",
    )

    def __init__(self, vehicle_id: VehicleId, plate: Plate) -> None:
        self._vehicle_id = vehicle_id
        self._plate = plate
        self._observation: Observation | None = None  # None until the first point
        self._candidate: StopCandidate | None = None
        self._open_stop: OpenStop | None = None  # I2: at most one

    @classmethod
    def initial(cls, vehicle_id: VehicleId, plate: Plate) -> "VehicleTracking":
        return cls(vehicle_id, plate)

    @classmethod
    def restore(
        cls,
        vehicle_id: VehicleId,
        plate: Plate,
        observation: Observation,
        candidate: StopCandidate | None,
        open_stop: OpenStop | None,
    ) -> "VehicleTracking":
        """Rebuild a stored aggregate; raises `InconsistentTracking` if it breaks an invariant."""
        _check_invariants(observation, candidate, open_stop)
        tracking = cls(vehicle_id, plate)
        tracking._observation = observation
        tracking._candidate = candidate
        tracking._open_stop = open_stop
        return tracking

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, VehicleTracking):
            return NotImplemented
        return self._state() == other._state()

    __hash__ = None  # type: ignore[assignment]  # mutable: not hashable

    def __repr__(self) -> str:  # no coordinates: an aggregate may end up in a log by accident
        return f"VehicleTracking({self._vehicle_id.value}, {self.status})"

    def _state(self) -> tuple[Any, ...]:
        return (self._vehicle_id, self._plate, self._observation, self._candidate, self._open_stop)

    @property
    def vehicle_id(self) -> VehicleId:
        return self._vehicle_id

    @property
    def plate(self) -> Plate:
        return self._plate

    @property
    def status(self) -> VehicleStatus | None:
        return self._observation.status if self._observation else None

    @property
    def last_location(self) -> GeoPoint | None:
        return self._observation.location if self._observation else None

    @property
    def last_seen_at(self) -> EventTime | None:
        return self._observation.seen_at if self._observation else None

    @property
    def last_received_at(self) -> ReceivedTime | None:
        return self._observation.received_at if self._observation else None

    @property
    def speed_kmh(self) -> float | None:
        return self._observation.speed_kmh if self._observation else None

    @property
    def current_zone(self) -> ZoneRef | None:
        return self._observation.zone if self._observation else None

    @property
    def candidate(self) -> StopCandidate | None:
        return self._candidate

    @property
    def open_stop(self) -> OpenStop | None:
        return self._open_stop

    @property
    def stopped_since(self) -> EventTime | None:
        if self.status is VehicleStatus.STOPPED and self._open_stop is not None:
            return self._open_stop.started_at
        return None

    def apply(
        self,
        point: TelemetryPoint,
        zones: Sequence[ZoneRef],
        config: TrackingConfig,
        policies: Sequence[AlertPolicy],
    ) -> ApplyOutcome:
        """Apply one point (callers sort by `recorded_at`); `zones` are the candidate zones."""
        kind = classify(point, self.last_seen_at, config.live_threshold)
        if kind is PointClass.LATE:  # I1: history only
            return ApplyOutcome(kind, [])
        previous = self.status
        self._observe(point, ZoneRef.most_severe(zones))
        events = self._follow_stop(point, config.rules)
        events.append(self._state_changed(previous, point.received_at))
        if kind is PointClass.LIVE:  # I4: deferred points never alert
            events.extend(self._evaluate_alerts(point.recorded_at, policies))
        return ApplyOutcome(kind, events)

    def sweep(
        self, now: ReceivedTime, config: TrackingConfig, policies: Sequence[AlertPolicy]
    ) -> list[DomainEvent]:
        """What the passing of time alone changes, with no new point (RF-10).

        Silent for more than `config.offline_after` by reception time (the device clock is not
        used): the vehicle goes offline and nothing else. Silence blocks alerts only from that
        point on: before it the vehicle is still reachable and its stop can alert. Otherwise the
        alert policies are evaluated, but only if the last point applied was live (I4): stops
        described by deferred data are the past.

        The alert clock is event time (I6) and the sweep only knows the server clock. A live point
        bounds a device clock that is behind: it was within `config.live_threshold` of the
        server's. A clock that is ahead is bounded by the ingestion's `FUTURE_TOLERANCE` (5 min),
        which is wider; the conversion is conservative all the same, because the server instant is
        never later than an event time that is ahead, so the alert is never early.
        """
        observation = self._observation
        if observation is None or observation.status is VehicleStatus.OFFLINE:
            return []
        if now.value - observation.received_at.value > config.offline_after:
            return [self._go_offline(observation, now)]
        if not is_live(observation.received_at, observation.seen_at, config.live_threshold):
            return []
        return self._evaluate_alerts(EventTime(now.value), policies)

    def _evaluate_alerts(
        self, now: EventTime, policies: Sequence[AlertPolicy]
    ) -> list[DomainEvent]:
        """Ask each policy about the open stop; each type alerts once per stop (I3)."""
        events: list[DomainEvent] = []
        for policy in policies:
            stop = self._open_stop
            if stop is None:
                break
            if policy.alert_type in stop.raised:
                continue
            alert = policy.evaluate(self, now)
            if alert is not None:
                self._open_stop = replace(stop, raised=stop.raised | {policy.alert_type})
                events.append(alert)
        return events

    def _go_offline(self, observation: Observation, now: ReceivedTime) -> VehicleStateChanged:
        self._observation = replace(observation, status=VehicleStatus.OFFLINE)
        return self._state_changed(observation.status, now)

    def _observe(self, point: TelemetryPoint, zone: ZoneRef | None) -> None:
        """Record the point; the status is set right after by `_follow_stop`."""
        received = point.received_at
        previous = self.last_received_at
        if previous is not None and previous.value > received.value:
            received = previous  # silence is measured from the latest reception
        self._observation = Observation(
            status=self.status or VehicleStatus.MOVING,
            location=point.position,
            seen_at=point.recorded_at,
            received_at=received,
            speed_kmh=point.speed_kmh,
            zone=zone,
        )

    def _set_status(self, status: VehicleStatus) -> None:
        if self._observation is None:
            raise InconsistentTracking("the status of a vehicle never observed cannot change")
        self._observation = replace(self._observation, status=status)

    def _follow_stop(self, point: TelemetryPoint, rules: StopDetectionRules) -> list[DomainEvent]:
        stop = self._open_stop
        if stop is None:
            return self._follow_candidate(point, rules)
        if not rules.is_exit(stop.anchor, point):
            self._set_status(VehicleStatus.STOPPED)
            return []
        self._open_stop = None
        ended = StopEnded(self._vehicle_id, stop.id, stop.started_at, point.recorded_at)
        return [ended, *self._follow_candidate(point, rules)]

    def _follow_candidate(
        self, point: TelemetryPoint, rules: StopDetectionRules
    ) -> list[DomainEvent]:
        self._set_status(VehicleStatus.MOVING)
        candidate = self._candidate
        if candidate is None or not rules.stays_in_candidate(candidate.anchor, point):
            self._restart_candidate(point, rules)
            return []
        elapsed = (point.recorded_at.value - candidate.since.value).total_seconds()
        if not rules.is_long_enough(elapsed):
            return []
        self._candidate = None
        self._set_status(VehicleStatus.STOPPED)
        stop = OpenStop(
            id=StopId.derive(self._vehicle_id, candidate.since),
            anchor=candidate.anchor,
            started_at=candidate.since,
            zone=self.current_zone,
        )
        self._open_stop = stop
        return [StopStarted(self._vehicle_id, stop.id, stop.anchor, stop.started_at, stop.zone)]

    def _restart_candidate(self, point: TelemetryPoint, rules: StopDetectionRules) -> None:
        """A slow, reliable point becomes the new anchor; anything else leaves no candidate."""
        starts = rules.is_slow(point) and rules.is_reliable(point)
        self._candidate = StopCandidate(point.position, point.recorded_at) if starts else None

    def _state_changed(
        self, previous: VehicleStatus | None, occurred_at: ReceivedTime
    ) -> VehicleStateChanged:
        observation = self._observation
        if observation is None:
            raise InconsistentTracking("a state change needs an observed vehicle")
        return VehicleStateChanged(
            event_id=StateEventId.derive(
                self._vehicle_id, observation.seen_at, observation.status, observation.zone
            ),
            vehicle_id=self._vehicle_id,
            plate=self._plate,
            status=observation.status,
            previous_status=previous,
            position=observation.location,
            speed_kmh=observation.speed_kmh,
            last_seen_at=observation.seen_at,
            stopped_since=self.stopped_since,
            zone=observation.zone,
            occurred_at=occurred_at,
        )
