"""Stop detection thresholds and the hysteresis decisions built on them (RF-07, I5)."""

from dataclasses import dataclass

from fleet.processor.domain.points import TelemetryPoint
from fleet.processor.domain.values import GeoPoint, InvalidValue

# A fix this imprecise says nothing reliable about where the vehicle is: it never moves the
# anchor nor ends a stop by distance. Fixed by the spec, not configurable.
MAX_RELIABLE_ACCURACY_M = 100.0


@dataclass(frozen=True, slots=True)
class StopDetectionRules:
    speed_kmh: float = 3.0
    radius_m: float = 30.0
    min_seconds: float = 60.0
    exit_speed_kmh: float = 5.0
    exit_radius_m: float = 50.0

    def __post_init__(self) -> None:
        if min(self.speed_kmh, self.radius_m, self.min_seconds) <= 0:
            raise InvalidValue("stop thresholds must be positive")
        if self.exit_speed_kmh < self.speed_kmh or self.exit_radius_m < self.radius_m:
            raise InvalidValue("exit thresholds must not be below the entry thresholds")

    @staticmethod
    def is_reliable(point: TelemetryPoint) -> bool:
        return point.accuracy_m is None or point.accuracy_m <= MAX_RELIABLE_ACCURACY_M

    def is_slow(self, point: TelemetryPoint) -> bool:
        """An unknown speed is never slow: a stop needs evidence."""
        return point.speed_kmh is not None and point.speed_kmh < self.speed_kmh

    def stays_in_candidate(self, anchor: GeoPoint, point: TelemetryPoint) -> bool:
        """Slow and, when the fix is reliable, inside the radius around the anchor."""
        if not self.is_slow(point):
            return False
        return not self.is_reliable(point) or anchor.distance_to(point.position) < self.radius_m

    def is_exit(self, anchor: GeoPoint, point: TelemetryPoint) -> bool:
        """Reaching the exit speed, or (with a reliable fix) going beyond the exit radius."""
        if point.speed_kmh is not None and point.speed_kmh >= self.exit_speed_kmh:
            return True
        return self.is_reliable(point) and anchor.distance_to(point.position) > self.exit_radius_m

    def is_long_enough(self, elapsed_seconds: float) -> bool:
        return elapsed_seconds > self.min_seconds
