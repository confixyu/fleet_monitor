"""GET /health of the processor: 200 while consuming, no authentication needed (RNF-11)."""

from collections.abc import Callable

import httpx
import pytest

from fleet.processor.interfaces.http.health import WorkerFailureWatch, create_health_app

pytestmark = pytest.mark.unit

THRESHOLD = 3
WATCH = WorkerFailureWatch(THRESHOLD)


def _client(
    consuming: bool,
    paused: list[str] | None = None,
    background: dict[str, Callable[[], bool]] | None = None,
) -> httpx.AsyncClient:
    app = create_health_app(lambda: consuming, lambda: paused or [], WATCH, background)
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
    app = create_health_app(lambda: True, lambda: paused, WATCH)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as http:
        assert (await http.get("/health")).status_code == 503
        paused.clear()
        assert (await http.get("/health")).status_code == 200


async def test_health_follows_the_state_of_the_consumer() -> None:
    state = {"consuming": True}
    app = create_health_app(lambda: state["consuming"], lambda: [], WATCH)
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


@pytest.mark.parametrize("dead", ["relay", "sweeper"])
async def test_health_reports_unavailable_when_the_relay_or_the_sweeper_died(dead: str) -> None:
    alive = {"relay": lambda: dead != "relay", "sweeper": lambda: dead != "sweeper"}
    async with _client(consuming=True, background=alive) as http:
        response = await http.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


async def test_health_is_ok_while_every_background_task_runs() -> None:
    async with _client(
        consuming=True, background={"relay": lambda: True, "sweeper": lambda: True}
    ) as http:
        response = await http.get("/health")

    assert response.status_code == 200


def _failing_client(
    failures: dict[str, int],
    paused: list[str] | None = None,
    alive: dict[str, Callable[[], bool]] | None = None,
) -> httpx.AsyncClient:
    app = create_health_app(
        lambda: True,
        lambda: paused or [],
        WorkerFailureWatch(
            THRESHOLD, {name: (lambda name=name: failures[name]) for name in failures}
        ),
        alive,
    )
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_health_is_degraded_after_the_threshold_and_ok_after_a_good_cycle() -> None:
    failures = {"sweeper": 0, "relay": 0}
    async with _failing_client(failures) as http:
        failures["sweeper"] = THRESHOLD - 1
        assert (await http.get("/health")).status_code == 200

        failures["sweeper"] = THRESHOLD
        response = await http.get("/health")
        assert response.status_code == 503
        assert response.json() == {"status": "degraded", "failing_workers": ["sweeper"]}

        failures["sweeper"] = 0  # a successful cycle resets the streak
        response = await http.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}


async def test_health_names_every_failing_worker() -> None:
    async with _failing_client({"sweeper": THRESHOLD, "relay": THRESHOLD + 5}) as http:
        response = await http.get("/health")

    assert response.json() == {"status": "degraded", "failing_workers": ["sweeper", "relay"]}


async def test_health_reports_paused_partitions_and_failing_workers_together() -> None:
    async with _failing_client({"relay": THRESHOLD}, paused=["telemetry.raw.v1:3"]) as http:
        response = await http.get("/health")

    assert response.status_code == 503
    assert response.json() == {
        "status": "degraded",
        "paused_partitions": ["telemetry.raw.v1:3"],
        "failing_workers": ["relay"],
    }


async def test_a_dead_worker_wins_over_failing_workers_and_paused_partitions() -> None:
    async with _failing_client(
        {"sweeper": THRESHOLD},
        paused=["telemetry.raw.v1:3"],
        alive={"relay": lambda: False},
    ) as http:
        response = await http.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


def _quarantine_client(
    rows: int,
    *,
    paused: list[str] | None = None,
    failing: dict[str, int] | None = None,
    alive: dict[str, Callable[[], bool]] | None = None,
) -> httpx.AsyncClient:
    failures = failing or {}
    app = create_health_app(
        lambda: True,
        lambda: paused or [],
        WorkerFailureWatch(
            THRESHOLD, {name: (lambda name=name: failures[name]) for name in failures}
        ),
        alive,
        lambda: rows,
    )
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_health_is_degraded_and_counts_the_quarantined_outbox_rows() -> None:
    async with _quarantine_client(2) as http:
        response = await http.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "quarantined_outbox_rows": 2}


async def test_health_is_ok_and_silent_when_no_outbox_row_is_quarantined() -> None:
    async with _quarantine_client(0) as http:
        response = await http.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_the_quarantine_is_reported_with_the_other_degraded_signals() -> None:
    async with _quarantine_client(
        1, paused=["telemetry.raw.v1:3"], failing={"relay": THRESHOLD}
    ) as http:
        response = await http.get("/health")

    assert response.json() == {
        "status": "degraded",
        "paused_partitions": ["telemetry.raw.v1:3"],
        "failing_workers": ["relay"],
        "quarantined_outbox_rows": 1,
    }


async def test_a_dead_worker_still_wins_over_a_quarantine() -> None:
    async with _quarantine_client(5, alive={"relay": lambda: False}) as http:
        response = await http.get("/health")

    assert response.json() == {"status": "unavailable"}
