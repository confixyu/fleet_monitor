"""`FleetQueryPort` over HTTP: asks `fleet-api` with the operator's own session.

Each attempt goes through the `fleet-api` circuit breaker; only timeouts, connection errors and
5xx count as failures. A transient failure is retried once with backoff, all inside one total
budget (the tool timeout), so a slow `fleet-api` can never hold a question longer than that.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from http import HTTPStatus
from typing import Any

import httpx

from fleet.agent.domain import (
    ActiveAlert,
    DataUnavailable,
    OperatorSession,
    Plate,
    Severity,
    StoppedVehicle,
    VehicleStatus,
    ZoneRef,
    ZoneType,
)
from fleet.shared.logging import log_event
from fleet.shared.resilience import (
    BackoffPolicy,
    CircuitBreaker,
    CircuitOpen,
    RetriesExhausted,
    retry_with_backoff,
)

logger = logging.getLogger(__name__)

STOPPED_PATH = "/v1/vehicles/stopped"
VEHICLES_PATH = "/v1/vehicles"
ALERTS_PATH = "/v1/alerts"


class FleetApiTransientError(Exception):
    """Timeout, connection error or 5xx: the failures that count for the breaker."""


class FleetApiRejected(Exception):  # noqa: N818
    """`fleet-api` answered, but not with what was asked for (4xx or an unreadable body)."""


@dataclass(frozen=True, slots=True)
class HttpFleetQueryConfig:
    base_url: str
    request_timeout_s: float  # one attempt
    budget_s: float  # the attempts, the backoff between them and everything else, together
    retry: BackoffPolicy


async def _real_sleep(delay_s: float) -> None:
    await asyncio.sleep(delay_s)


def _zone(raw: Mapping[str, Any] | None) -> ZoneRef | None:
    return None if raw is None else ZoneRef(str(raw["name"]), str(raw["zone_type"]))


def _optional_time(raw: str | None) -> datetime | None:
    return None if raw is None else datetime.fromisoformat(raw)


def _stopped(raw: Mapping[str, Any]) -> StoppedVehicle:
    return StoppedVehicle(str(raw["plate"]), int(raw["stopped_for_minutes"]), _zone(raw["zone"]))


def _vehicle(raw: Mapping[str, Any]) -> VehicleStatus:
    speed = raw["speed_kmh"]
    return VehicleStatus(
        plate=str(raw["plate"]),
        status=str(raw["status"]),
        speed_kmh=None if speed is None else float(speed),
        last_seen_at=datetime.fromisoformat(raw["last_seen_at"]),
        stopped_since=_optional_time(raw["stopped_since"]),
        zone=_zone(raw["zone"]),
    )


def _alert(raw: Mapping[str, Any]) -> ActiveAlert:
    return ActiveAlert(
        plate=str(raw["plate"]),
        severity=str(raw["severity"]),
        alert_type=str(raw["alert_type"]),
        triggered_at=datetime.fromisoformat(raw["triggered_at"]),
        zone=_zone(raw["zone"]),
    )


class HttpFleetQuery:
    def __init__(
        self,
        client: httpx.AsyncClient,
        config: HttpFleetQueryConfig,
        breaker: CircuitBreaker,
        sleep: Callable[[float], Awaitable[None]] = _real_sleep,
    ) -> None:
        self._client = client
        self._config = config
        self._breaker = breaker
        self._sleep = sleep

    async def find_stopped(
        self, min_minutes: int, zone_type: ZoneType | None, session: OperatorSession
    ) -> Sequence[StoppedVehicle]:
        params: dict[str, str] = {"min_minutes": str(min_minutes)}
        if zone_type is not None:
            params["zone_type"] = zone_type.value
        return self._parse(await self._get(STOPPED_PATH, params, session), _stopped)

    async def find_vehicle(self, plate: Plate, session: OperatorSession) -> VehicleStatus | None:
        found = self._parse(
            await self._get(VEHICLES_PATH, {"plate": plate.value}, session), _vehicle
        )
        return found[0] if found else None

    async def list_alerts(
        self, severity: Severity | None, limit: int, session: OperatorSession
    ) -> Sequence[ActiveAlert]:
        params: dict[str, str] = {"limit": str(limit)}
        if severity is not None:
            params["severity"] = severity.value
        return self._parse(await self._get(ALERTS_PATH, params, session), _alert)

    @staticmethod
    def _parse[T](body: Any, build: Callable[[Mapping[str, Any]], T]) -> list[T]:
        try:
            if not isinstance(body, list):
                raise TypeError("expected a list")
            return [build(item) for item in body]
        except (KeyError, TypeError, ValueError):
            log_event(logger, "fleet_query_unreadable", level=logging.ERROR)
            raise DataUnavailable("fleet-api answered with an unreadable body") from None

    async def _get(self, path: str, params: Mapping[str, str], session: OperatorSession) -> Any:
        """The decoded JSON body, or `DataUnavailable` whatever went wrong (nothing else leaks)."""
        try:
            async with asyncio.timeout(self._config.budget_s):
                return await retry_with_backoff(
                    lambda: self._breaker.call(lambda: self._attempt(path, params, session)),
                    retryable=(FleetApiTransientError,),
                    policy=self._config.retry,
                    sleep=self._sleep,
                )
        except (
            TimeoutError,
            RetriesExhausted,
            CircuitOpen,
            FleetApiRejected,
            FleetApiTransientError,
        ) as exc:
            log_event(
                logger, "fleet_query_failed", level=logging.WARNING, reason=type(exc).__name__
            )
            raise DataUnavailable("fleet-api could not answer") from None

    async def _attempt(self, path: str, params: Mapping[str, str], session: OperatorSession) -> Any:
        try:
            response = await self._client.get(
                self._config.base_url + path,
                params=params,
                headers={"Authorization": f"Bearer {session.token}"},
                timeout=self._config.request_timeout_s,
            )
        except httpx.HTTPError:
            raise FleetApiTransientError("request failed") from None
        if response.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR:
            raise FleetApiTransientError(f"status {response.status_code}")
        if response.status_code != HTTPStatus.OK:
            raise FleetApiRejected(f"status {response.status_code}")
        try:
            return response.json()
        except ValueError:
            raise FleetApiRejected("unreadable body") from None
