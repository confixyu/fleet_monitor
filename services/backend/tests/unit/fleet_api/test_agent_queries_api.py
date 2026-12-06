"""Queries the agent relies on: stopped vehicles, plate and severity filters, Bearer sessions."""

import uuid
from datetime import timedelta

import httpx
import pytest

from fleet.fleet_api.domain.values import ZoneView
from tests.fakes.clock import T0, FixedClock
from tests.fakes.fleet_api import FakeFleetRead, alert_view, vehicle_view
from tests.support.tokens import mint_token
from tests.unit.fleet_api.test_api import (
    SESSION_KEY,
    Setup,
    _cookie_header,
    _session_cookie,
)

pytestmark = pytest.mark.unit

CRITICAL = ZoneView(uuid.UUID(int=900), "North Port", "critical")
DEPOT = ZoneView(uuid.UUID(int=901), "Main Depot", "depot")
STOPPED = "/v1/vehicles/stopped"


def _setup() -> Setup:
    reader = FakeFleetRead(
        vehicles=[
            vehicle_view(1, "stopped", stopped_since=T0 - timedelta(minutes=25), zone=CRITICAL),
            vehicle_view(2, "stopped", stopped_since=T0 - timedelta(minutes=10), zone=CRITICAL),
            vehicle_view(3, "stopped", stopped_since=T0 - timedelta(minutes=40), zone=DEPOT),
            vehicle_view(4, "moving"),
        ],
        alerts=[alert_view(1, "critical"), alert_view(2, "warning")],
    )
    return Setup(reader=reader, clock=FixedClock(T0))


def _bearer(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


async def _get(setup: Setup, path: str, headers: dict[str, str] | None = None) -> httpx.Response:
    async with setup.client() as http:
        return await http.get(
            path, headers=_cookie_header(_session_cookie()) if headers is None else headers
        )


async def test_stopped_vehicles_are_filtered_by_minutes_and_zone_type() -> None:
    response = await _get(_setup(), f"{STOPPED}?min_minutes=20&zone_type=critical")

    assert response.status_code == 200
    body = response.json()
    assert [v["plate"] for v in body] == ["ABC001"]
    assert body[0]["stopped_for_minutes"] == 25
    assert body[0]["zone"]["zone_type"] == "critical"
    assert "lat" not in body[0]


async def test_stopped_vehicles_without_zone_type_include_every_zone_oldest_first() -> None:
    response = await _get(_setup(), f"{STOPPED}?min_minutes=20")

    assert [v["plate"] for v in response.json()] == ["ABC003", "ABC001"]


@pytest.mark.parametrize(
    "query",
    ["", "?min_minutes=0", "?min_minutes=1441", "?min_minutes=x", "?min_minutes=5&zone_type=lobby"],
)
async def test_stopped_vehicles_with_invalid_arguments_answer_422_without_a_query(
    query: str,
) -> None:
    setup = _setup()

    response = await _get(setup, STOPPED + query)

    assert response.status_code == 422
    assert isinstance(setup.reader, FakeFleetRead)
    assert setup.reader.queries == 0


async def test_vehicles_are_searched_by_exact_plate() -> None:
    found = await _get(_setup(), "/v1/vehicles?plate=ABC002")
    missing = await _get(_setup(), "/v1/vehicles?plate=ZZZ999")

    assert [v["plate"] for v in found.json()] == ["ABC002"]
    assert missing.json() == []


@pytest.mark.parametrize("plate", ["ab", "abc001", "ABC 001", "ABC001%0A", "A" * 11])
async def test_a_plate_out_of_format_answers_422(plate: str) -> None:
    response = await _get(_setup(), f"/v1/vehicles?plate={plate}")

    assert response.status_code == 422


async def test_alerts_are_filtered_by_severity() -> None:
    response = await _get(_setup(), "/v1/alerts?severity=warning")

    assert [a["plate"] for a in response.json()] == ["ABC002"]


async def test_an_unknown_severity_answers_422() -> None:
    assert (await _get(_setup(), "/v1/alerts?severity=fatal")).status_code == 422


async def test_a_valid_bearer_session_reads_the_stopped_vehicles() -> None:
    token = _session_cookie()["session"]

    response = await _get(_setup(), f"{STOPPED}?min_minutes=20", _bearer(token))

    assert response.status_code == 200
    assert len(response.json()) == 2


async def test_b1_a_device_token_as_bearer_answers_401() -> None:
    response = await _get(_setup(), f"{STOPPED}?min_minutes=20", _bearer(mint_token(SESSION_KEY)))

    assert response.status_code == 401


@pytest.mark.parametrize("header", ["Bearer garbage", "Basic abc", "Bearer", "bearer  "])
async def test_b1_a_malformed_authorization_header_answers_401(header: str) -> None:
    response = await _get(_setup(), "/v1/vehicles", {"authorization": header})

    assert response.status_code == 401


async def test_the_cookie_wins_when_both_a_cookie_and_a_bearer_arrive() -> None:
    valid = _session_cookie()["session"]
    headers = {**_cookie_header({"session": "garbage"}), **_bearer(valid)}

    response = await _get(_setup(), "/v1/vehicles", headers)

    assert response.status_code == 401
