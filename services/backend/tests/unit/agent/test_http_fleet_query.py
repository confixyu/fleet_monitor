"""HttpFleetQuery over httpx.MockTransport: Bearer session, retry budget, breaker accounting."""

import asyncio
import json
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest

from fleet.agent.domain import DataUnavailable, Plate, Severity, ZoneType
from fleet.agent.infrastructure.http_fleet_query import (
    FleetApiTransientError,
    HttpFleetQuery,
    HttpFleetQueryConfig,
)
from fleet.shared.resilience import BackoffPolicy, CircuitBreaker, CircuitState
from tests.fakes.agent import SESSION
from tests.fakes.clock import T0, FixedClock

pytestmark = pytest.mark.unit

THRESHOLD = 5
RESET_S = 30.0
STOPPED_BODY = [
    {
        "vehicle_id": "00000000-0000-0000-0000-000000000001",
        "plate": "SIM-0001",
        "stopped_since": "2026-12-05T14:35:00Z",
        "stopped_for_minutes": 25,
        "zone": {
            "id": "00000000-0000-0000-0000-000000000384",
            "name": "North Port",
            "zone_type": "critical",
        },
    }
]
VEHICLE_BODY = [
    {
        "vehicle_id": "00000000-0000-0000-0000-000000000001",
        "plate": "SIM-0001",
        "status": "stopped",
        "lat": 4.65,
        "lon": -74.08,
        "speed_kmh": 0.0,
        "last_seen_at": "2026-12-05T14:59:00Z",
        "stopped_since": "2026-12-05T14:35:00Z",
        "zone": None,
    }
]
ALERT_BODY = [
    {
        "id": "00000000-0000-0000-0000-000000002711",
        "alert_type": "PROLONGED_STOP_IN_CRITICAL_ZONE",
        "severity": "critical",
        "vehicle_id": "00000000-0000-0000-0000-000000000001",
        "plate": "SIM-0001",
        "zone": {
            "id": "00000000-0000-0000-0000-000000000384",
            "name": "North Port",
            "zone_type": "critical",
        },
        "triggered_at": "2026-12-05T15:00:00Z",
        "message": "Vehicle SIM-0001 has a prolonged stop",
    }
]


class FleetApi:
    """A scripted fleet-api behind `httpx.MockTransport`: records requests, answers by script."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.script: list[Callable[[httpx.Request], httpx.Response]] = []

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        step = self.script[min(len(self.requests), len(self.script)) - 1]
        return step(request)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self._handle))


def ok(body: Any) -> Callable[[httpx.Request], httpx.Response]:
    return lambda _: httpx.Response(200, json=body)


def status(code: int) -> Callable[[httpx.Request], httpx.Response]:
    return lambda _: httpx.Response(code, json={"title": "x"})


def raises(error: Exception) -> Callable[[httpx.Request], httpx.Response]:
    def step(_: httpx.Request) -> httpx.Response:
        raise error

    return step


class Setup:
    def __init__(self, budget_s: float = 5.0, max_attempts: int = 2) -> None:
        self.api = FleetApi()
        self.clock = FixedClock(T0)
        self.breaker = CircuitBreaker(
            self.clock, THRESHOLD, RESET_S, transient=(FleetApiTransientError,)
        )
        self.sleeps: list[float] = []

        async def sleep(delay_s: float) -> None:
            self.sleeps.append(delay_s)

        self.fleet = HttpFleetQuery(
            self.api.client(),
            HttpFleetQueryConfig(
                "http://fleet-api:8000", 3.0, budget_s, BackoffPolicy(0.1, 0.2, max_attempts)
            ),
            self.breaker,
            sleep,
        )


@pytest.fixture
def setup() -> Iterator[Setup]:
    yield Setup()


async def test_the_session_goes_as_a_bearer_header_with_the_typed_query(setup: Setup) -> None:
    setup.api.script = [ok(STOPPED_BODY)]

    stopped = await setup.fleet.find_stopped(20, ZoneType.CRITICAL, SESSION)

    request = setup.api.requests[0]
    assert request.headers["authorization"] == f"Bearer {SESSION.token}"
    assert request.url.path == "/v1/vehicles/stopped"
    assert dict(request.url.params) == {"min_minutes": "20", "zone_type": "critical"}
    assert [(v.plate, v.stopped_for_minutes) for v in stopped] == [("SIM-0001", 25)]
    assert stopped[0].zone is not None
    assert stopped[0].zone.zone_type == "critical"


async def test_the_zone_type_is_left_out_when_it_is_not_given(setup: Setup) -> None:
    setup.api.script = [ok([])]

    await setup.fleet.find_stopped(5, None, SESSION)

    assert dict(setup.api.requests[0].url.params) == {"min_minutes": "5"}


async def test_a_vehicle_is_found_by_plate_without_its_coordinates(setup: Setup) -> None:
    setup.api.script = [ok(VEHICLE_BODY), ok([])]

    vehicle = await setup.fleet.find_vehicle(Plate("SIM-0001"), SESSION)
    missing = await setup.fleet.find_vehicle(Plate("ZZZ-999"), SESSION)

    assert dict(setup.api.requests[0].url.params) == {"plate": "SIM-0001"}
    assert vehicle is not None
    assert (vehicle.plate, vehicle.status, vehicle.zone) == ("SIM-0001", "stopped", None)
    assert not hasattr(vehicle, "lat")
    assert missing is None


async def test_alerts_are_asked_with_their_severity_and_limit(setup: Setup) -> None:
    setup.api.script = [ok(ALERT_BODY)]

    alerts = await setup.fleet.list_alerts(Severity.CRITICAL, 51, SESSION)

    assert dict(setup.api.requests[0].url.params) == {"severity": "critical", "limit": "51"}
    assert [(a.plate, a.severity) for a in alerts] == [("SIM-0001", "critical")]


async def test_a_transient_failure_is_retried_once_and_the_retry_can_succeed(setup: Setup) -> None:
    setup.api.script = [status(503), ok(STOPPED_BODY)]

    stopped = await setup.fleet.find_stopped(20, None, SESSION)

    assert len(setup.api.requests) == 2
    assert len(stopped) == 1
    assert len(setup.sleeps) == 1
    assert setup.sleeps[0] <= 0.1  # backoff with jitter, bounded


async def test_two_transient_failures_in_a_row_give_up_as_unavailable(setup: Setup) -> None:
    setup.api.script = [status(500)]

    with pytest.raises(DataUnavailable):
        await setup.fleet.find_stopped(20, None, SESSION)

    assert len(setup.api.requests) == 2


@pytest.mark.parametrize(
    "failure",
    [
        status(500),
        status(502),
        raises(httpx.ReadTimeout("slow")),
        raises(httpx.ConnectError("refused")),
    ],
    ids=["500", "502", "timeout", "connection"],
)
async def test_server_errors_timeouts_and_connection_errors_open_the_breaker(
    setup: Setup, failure: Callable[[httpx.Request], httpx.Response]
) -> None:
    setup.api.script = [failure]

    for _ in range(3):  # two attempts each: the fifth failure opens it during the third question
        with pytest.raises(DataUnavailable):
            await setup.fleet.find_stopped(20, None, SESSION)

    assert setup.breaker.state is CircuitState.OPEN
    assert len(setup.api.requests) == THRESHOLD


async def test_with_the_breaker_open_there_is_no_http_call(setup: Setup) -> None:
    setup.api.script = [status(500)]
    for _ in range(3):
        with pytest.raises(DataUnavailable):
            await setup.fleet.find_stopped(20, None, SESSION)
    sent_before = len(setup.api.requests)

    with pytest.raises(DataUnavailable):
        await setup.fleet.find_vehicle(Plate("SIM-0001"), SESSION)

    assert len(setup.api.requests) == sent_before


@pytest.mark.parametrize("code", [400, 401, 403, 404, 422, 429])
async def test_client_errors_do_not_count_for_the_breaker_nor_are_retried(
    setup: Setup, code: int
) -> None:
    setup.api.script = [status(code)]

    for _ in range(THRESHOLD * 2):
        with pytest.raises(DataUnavailable):
            await setup.fleet.find_stopped(20, None, SESSION)

    assert setup.breaker.state is CircuitState.CLOSED
    assert len(setup.api.requests) == THRESHOLD * 2  # one attempt per question: no retry


async def test_an_unreadable_answer_is_unavailable_data_and_does_not_open_the_breaker(
    setup: Setup,
) -> None:
    setup.api.script = [ok({"not": "a list"}), lambda _: httpx.Response(200, content=b"<html>")]

    for _ in range(THRESHOLD * 2):
        with pytest.raises(DataUnavailable):
            await setup.fleet.find_stopped(20, None, SESSION)

    assert setup.breaker.state is CircuitState.CLOSED


async def test_the_whole_call_gives_up_when_the_budget_ends() -> None:
    setup = Setup(budget_s=0.05)

    async def hangs(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(10)
        return httpx.Response(200, json=[])

    setup.fleet = HttpFleetQuery(
        httpx.AsyncClient(transport=httpx.MockTransport(hangs)),
        HttpFleetQueryConfig("http://fleet-api:8000", 3.0, 0.05, BackoffPolicy(0.1, 0.2, 2)),
        setup.breaker,
    )

    started = asyncio.get_running_loop().time()
    with pytest.raises(DataUnavailable):
        await setup.fleet.find_stopped(20, None, SESSION)

    assert asyncio.get_running_loop().time() - started < 1.0
    assert setup.breaker.state is CircuitState.CLOSED  # an abandoned call teaches nothing


async def test_the_request_body_of_the_error_and_the_token_never_reach_the_exception(
    setup: Setup,
) -> None:
    setup.api.script = [
        lambda _: httpx.Response(500, content=json.dumps({"detail": "secret"}).encode())
    ]

    with pytest.raises(DataUnavailable) as raised:
        await setup.fleet.find_stopped(20, None, SESSION)

    assert SESSION.token not in repr(raised.value)
    assert "secret" not in repr(raised.value)
