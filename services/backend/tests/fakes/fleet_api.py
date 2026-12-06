"""In-memory fakes of the `fleet_api` ports."""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from fleet.fleet_api.domain.values import (
    AlertView,
    OperatorAccount,
    OperatorId,
    Principal,
    VehicleView,
    ZoneView,
)

OPERATOR_EMAIL = "operator@example.com"
OPERATOR_PASSWORD = "correct horse battery staple"  # noqa: S105 - test constant
OPERATOR_ID = OperatorId(uuid.UUID("0193a6c2-1111-7000-8000-000000000001"))
PORT_ZONE = ZoneView(uuid.UUID(int=900), "North Port", "critical")


def vehicle_view(
    number: int,
    status: str = "moving",
    seen_at: datetime | None = None,
    stopped_since: datetime | None = None,
    zone: ZoneView | None = None,
) -> VehicleView:
    return VehicleView(
        vehicle_id=uuid.UUID(int=number),
        plate=f"ABC{number:03d}",
        status=status,
        lat=4.65 + number / 10_000,
        lon=-74.08,
        speed_kmh=30.0,
        last_seen_at=seen_at or datetime(2026, 12, 5, 15, 0, 0, tzinfo=UTC),
        stopped_since=stopped_since,
        zone=zone,
    )


def alert_view(number: int, severity: str = "critical") -> AlertView:
    return AlertView(
        id=uuid.UUID(int=10_000 + number),
        alert_type="PROLONGED_STOP_IN_CRITICAL_ZONE",
        severity=severity,
        vehicle_id=uuid.UUID(int=number),
        plate=f"ABC{number:03d}",
        zone=PORT_ZONE,
        triggered_at=datetime(2026, 12, 5, 15, 0, number, tzinfo=UTC),
        message=f"Vehicle ABC{number:03d} has been stopped for 20 minutes",
    )


class FakeHasher:
    """`hash` is `"hash:" + password`; counts the burned checks."""

    def __init__(self) -> None:
        self.unknown_checks = 0

    async def verify(self, password_hash: str, password: str) -> bool:
        return password_hash == f"hash:{password}"

    async def verify_unknown(self, password: str) -> None:
        self.unknown_checks += 1


class FakeOperators:
    def __init__(self) -> None:
        self.accounts = {
            OPERATOR_EMAIL: OperatorAccount(
                OPERATOR_ID, OPERATOR_EMAIL, f"hash:{OPERATOR_PASSWORD}", "operator"
            )
        }

    async def find_enabled_by_email(self, email: str) -> OperatorAccount | None:
        return self.accounts.get(email)


class FakeSessionIssuer:
    def issue(self, principal: Principal) -> str:
        return f"session-of:{principal.operator_id.value}"


class FakeFleetRead:
    def __init__(
        self, vehicles: Sequence[VehicleView] = (), alerts: Sequence[AlertView] = ()
    ) -> None:
        self.vehicles = list(vehicles)
        self.alerts = list(alerts)
        self.requested_limits: list[int] = []
        self.queries = 0  # how many reads reached the repository

    async def list_vehicles(self, plate: str | None = None) -> Sequence[VehicleView]:
        self.queries += 1
        return [v for v in self.vehicles if plate is None or v.plate == plate]

    async def list_open_alerts(
        self, limit: int, severity: str | None = None
    ) -> Sequence[AlertView]:
        self.queries += 1
        self.requested_limits.append(limit)
        return [a for a in self.alerts if severity is None or a.severity == severity][:limit]

    async def list_stopped(
        self, stopped_before: datetime, zone_type: str | None
    ) -> Sequence[VehicleView]:
        self.queries += 1
        stopped = [
            v
            for v in self.vehicles
            if v.status == "stopped"
            and v.stopped_since is not None
            and v.stopped_since <= stopped_before
            and (zone_type is None or (v.zone is not None and v.zone.zone_type == zone_type))
        ]
        return sorted(stopped, key=lambda v: v.stopped_since or stopped_before)  # oldest stop first
