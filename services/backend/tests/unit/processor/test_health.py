"""GET /health of the processor: 200 while consuming, no authentication needed (RNF-11)."""

import httpx
import pytest

from fleet.processor.interfaces.http.health import create_health_app

pytestmark = pytest.mark.unit


def _client(consuming: bool, paused: list[str] | None = None) -> httpx.AsyncClient:
    app = create_health_app(lambda: consuming, lambda: paused or [])
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_health_is_ok_while_consuming_without_credentials() -> None:
    async with _client(consuming=True) as http:
        response = await http.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_health_reports_unavailable_when_consumption_stopped() -> None:
    async with _client(consuming=False) as http:
        response = await http.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


async def test_health_is_degraded_while_a_partition_is_paused() -> None:
    async with _client(consuming=True, paused=["telemetry.raw.v1:3"]) as http:
        response = await http.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "paused_partitions": ["telemetry.raw.v1:3"]}


async def test_health_recovers_when_the_paused_partitions_are_gone() -> None:
    paused = ["telemetry.raw.v1:3"]
    app = create_health_app(lambda: True, lambda: paused)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as http:
        assert (await http.get("/health")).status_code == 503
        paused.clear()
        assert (await http.get("/health")).status_code == 200


async def test_health_follows_the_state_of_the_consumer() -> None:
    state = {"consuming": True}
    app = create_health_app(lambda: state["consuming"], lambda: [])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as http:
        assert (await http.get("/health")).status_code == 200
        state["consuming"] = False
        assert (await http.get("/health")).status_code == 503


async def test_nothing_else_is_exposed() -> None:
    async with _client(consuming=True) as http:
        for path in ("/", "/docs", "/openapi.json", "/metrics"):
            assert (await http.get(path)).status_code == 404
