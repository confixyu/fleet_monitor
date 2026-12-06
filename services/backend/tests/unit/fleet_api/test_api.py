"""`fleet_api` HTTP over ASGI with fakes: sessions, origin, limits, errors, headers, SSE."""

import asyncio
import time
import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie
from typing import Any

import httpx
import pytest
from starlette.types import ASGIApp

from fleet.fleet_api.application.live_fleet_feed import LiveFleetFeed
from fleet.fleet_api.application.use_cases.list_open_alerts import ListOpenAlerts
from fleet.fleet_api.application.use_cases.list_stopped_vehicles import ListStoppedVehicles
from fleet.fleet_api.application.use_cases.list_vehicles import ListVehicles
from fleet.fleet_api.application.use_cases.login import Login
from fleet.fleet_api.domain.values import AlertView, VehicleView
from fleet.fleet_api.infrastructure.session_token_issuer import EdDsaSessionIssuer
from fleet.fleet_api.interfaces.http.app import create_app
from fleet.fleet_api.interfaces.http.dependencies import FleetApiDependencies, HttpConfig
from fleet.fleet_api.interfaces.http.login_rate_limiter import LoginRateLimiter
from fleet.shared.clock import Clock, SystemClock
from fleet.shared.security import SessionIdentity, SessionTokenIssuer, SessionTokenVerifier
from tests.fakes.clock import FixedClock
from tests.fakes.fleet_api import (
    OPERATOR_EMAIL,
    OPERATOR_ID,
    OPERATOR_PASSWORD,
    FakeFleetRead,
    FakeHasher,
    FakeOperators,
    alert_view,
    vehicle_view,
)
from tests.support.sse import open_stream
from tests.support.tokens import generate_key, mint_token, private_pem, public_pem

pytestmark = pytest.mark.unit

ORIGIN = "https://dashboard.example"
ISSUER = "fleet-monitor"
AUDIENCE = "fleet-dashboard"
SESSION_TTL = timedelta(hours=8)
SESSION_KEY = generate_key()
OTHER_KEY = generate_key()
MAX_LOGINS = 5
PROTECTED_GET = ["/v1/vehicles", "/v1/alerts", "/v1/auth/me", "/v1/stream"]
SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "cache-control": "no-store",
}
LOGIN = "/v1/auth/login"
WRONG_PASSWORD = "wrong"  # noqa: S105 - test constant
SAME_REQUEST_ID = {"X-Request-ID": "same-request-id"}


class ExplodingRead:
    async def list_vehicles(self, plate: str | None = None) -> Sequence[VehicleView]:
        raise RuntimeError("secret internal detail at /srv/app/db.py")

    async def list_open_alerts(
        self, limit: int, severity: str | None = None
    ) -> Sequence[AlertView]:
        raise RuntimeError("secret internal detail at /srv/app/db.py")

    async def list_stopped(
        self, stopped_before: datetime, zone_type: str | None
    ) -> Sequence[VehicleView]:
        raise RuntimeError("secret internal detail at /srv/app/db.py")


def _session_issuer(key: Any = SESSION_KEY, ttl: timedelta = SESSION_TTL) -> SessionTokenIssuer:
    return SessionTokenIssuer(private_pem(key), ISSUER, AUDIENCE, ttl, SystemClock())


def _cookie_header(cookie: dict[str, str]) -> dict[str, str]:
    """The `Cookie` header, set directly (httpx deprecates per-request `cookies=`)."""
    return {"cookie": "; ".join(f"{k}={v}" for k, v in cookie.items())}


def _session_cookie(**overrides: Any) -> dict[str, str]:
    identity = SessionIdentity(OPERATOR_ID.value, OPERATOR_EMAIL, "operator")
    return {"session": _session_issuer(**overrides).issue(identity)}


class Setup:
    def __init__(
        self,
        reader: Any = None,
        trust_forwarded_for: bool = False,
        feed_alive: bool = True,
        clock: Clock | None = None,
    ) -> None:
        self.feed_alive = feed_alive
        self.clock: Clock = clock or SystemClock()
        self.reader = reader or FakeFleetRead(
            vehicles=[vehicle_view(1), vehicle_view(2, "stopped")],
            alerts=[alert_view(2), alert_view(1)],
        )
        self.feed = LiveFleetFeed(self.clock, 0.05, 1000, 50)
        self.hasher = FakeHasher()
        self.app: ASGIApp = create_app(
            HttpConfig(
                max_body_bytes=1000,
                allowed_origin=ORIGIN,
                session_max_age_s=int(SESSION_TTL.total_seconds()),
                heartbeat_s=0.2,
                snapshot_alerts=200,
                trust_forwarded_for=trust_forwarded_for,
            ),
            FleetApiDependencies(
                login=Login(FakeOperators(), self.hasher, EdDsaSessionIssuer(_session_issuer())),
                list_vehicles=ListVehicles(self.reader),
                list_open_alerts=ListOpenAlerts(self.reader),
                list_stopped_vehicles=ListStoppedVehicles(self.reader, self.clock),
                feed=self.feed,
                session_verifier=SessionTokenVerifier(public_pem(SESSION_KEY), ISSUER, AUDIENCE),
                login_limiter=LoginRateLimiter(SystemClock(), MAX_LOGINS, 60.0),
                clock=self.clock,
                is_feed_alive=lambda: self.feed_alive,
            ),
        )

    def client(self) -> httpx.AsyncClient:
        # A 500 is an answer, not a crash of the test: the server handler already replied.
        transport = httpx.ASGITransport(app=self.app, raise_app_exceptions=False)
        return httpx.AsyncClient(transport=transport, base_url="http://test")


@pytest.fixture
def setup() -> Setup:
    return Setup()


@pytest.fixture
async def client(setup: Setup) -> AsyncIterator[httpx.AsyncClient]:
    async with setup.client() as http:
        yield http


def _credentials(**overrides: str) -> dict[str, str]:
    return {"email": OPERATOR_EMAIL, "password": OPERATOR_PASSWORD, **overrides}


async def _login(client: httpx.AsyncClient, origin: str | None = ORIGIN, **body: str) -> Any:
    headers = {} if origin is None else {"Origin": origin}
    return await client.post(LOGIN, json=_credentials(**body), headers=headers)


# --- B1: every route but /health and login needs a valid session -----------------------------


@pytest.mark.parametrize("path", PROTECTED_GET)
async def test_b1_without_a_cookie_every_protected_route_answers_401(
    client: httpx.AsyncClient, path: str
) -> None:
    response = await client.get(path)

    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"


async def test_b1_logout_without_a_cookie_answers_401(client: httpx.AsyncClient) -> None:
    response = await client.post("/v1/auth/logout", headers={"Origin": ORIGIN})

    assert response.status_code == 401


@pytest.mark.parametrize("path", PROTECTED_GET)
async def test_b1_a_device_token_as_the_cookie_answers_401(
    client: httpx.AsyncClient, path: str
) -> None:
    device_token = mint_token(SESSION_KEY)  # valid device token, even signed with the same key

    response = await client.get(path, headers=_cookie_header({"session": device_token}))

    assert response.status_code == 401


@pytest.mark.parametrize(
    "cookie",
    [
        _session_cookie(ttl=timedelta(hours=-1)),
        _session_cookie(key=OTHER_KEY),
        {"session": "not-a-jwt"},
        {"session": ""},
    ],
    ids=["expired", "other-key", "garbage", "empty"],
)
async def test_b1_an_invalid_session_cookie_answers_401(
    client: httpx.AsyncClient, cookie: dict[str, str]
) -> None:
    response = await client.get("/v1/vehicles", headers=_cookie_header(cookie))

    assert response.status_code == 401


async def test_a_valid_session_reads_the_vehicles_in_the_documented_shape(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/v1/vehicles", headers=_cookie_header(_session_cookie()))

    assert response.status_code == 200
    body = response.json()
    assert [v["plate"] for v in body] == ["ABC001", "ABC002"]
    assert set(body[0]) == {
        "vehicle_id",
        "plate",
        "status",
        "lat",
        "lon",
        "speed_kmh",
        "last_seen_at",
        "stopped_since",
        "zone",
    }


async def test_me_returns_the_operator_of_the_session(client: httpx.AsyncClient) -> None:
    response = await client.get("/v1/auth/me", headers=_cookie_header(_session_cookie()))

    assert response.json() == {
        "id": str(OPERATOR_ID.value),
        "email": OPERATOR_EMAIL,
        "role": "operator",
    }


async def test_health_needs_no_session(client: httpx.AsyncClient) -> None:
    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


# --- login: cookie attributes, B7 origin, B8 abuse --------------------------------------------


async def test_a_correct_login_answers_204_with_a_hardened_session_cookie(
    client: httpx.AsyncClient,
) -> None:
    response = await _login(client)

    assert response.status_code == 204
    assert response.content == b""
    cookie = SimpleCookie()
    cookie.load(response.headers["set-cookie"])
    morsel = cookie["session"]
    assert morsel["httponly"] is True
    assert morsel["secure"] is True
    assert morsel["samesite"].lower() == "strict"
    assert morsel["path"] == "/"
    assert int(morsel["max-age"]) == int(SESSION_TTL.total_seconds())
    verified = SessionTokenVerifier(public_pem(SESSION_KEY), ISSUER, AUDIENCE).verify(morsel.value)
    assert verified.identity.operator_id == OPERATOR_ID.value


async def test_the_session_of_a_login_opens_the_protected_routes(
    client: httpx.AsyncClient, setup: Setup
) -> None:
    login = await _login(client)
    token = SimpleCookie(login.headers["set-cookie"])["session"].value

    response = await client.get("/v1/vehicles", headers=_cookie_header({"session": token}))

    assert response.status_code == 200


@pytest.mark.parametrize("origin", ["https://evil.example", ORIGIN + ".evil.example", "null", None])
async def test_b7_login_from_another_origin_answers_403_without_cors_headers(
    client: httpx.AsyncClient, origin: str | None
) -> None:
    response = await _login(client, origin=origin)

    assert response.status_code == 403
    assert not [h for h in response.headers if h.lower().startswith("access-control-")]
    assert "set-cookie" not in response.headers


async def test_b7_logout_from_another_origin_answers_403_and_keeps_the_session(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post(
        "/v1/auth/logout",
        headers={"Origin": "https://evil.example", **_cookie_header(_session_cookie())},
    )

    assert response.status_code == 403
    assert "set-cookie" not in response.headers


async def test_b7_a_preflight_from_another_origin_gets_no_cors_headers(
    client: httpx.AsyncClient,
) -> None:
    response = await client.options(
        "/v1/vehicles",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )

    assert not [h for h in response.headers if h.lower().startswith("access-control-")]


async def test_logout_clears_the_cookie(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/v1/auth/logout", headers={"Origin": ORIGIN, **_cookie_header(_session_cookie())}
    )

    assert response.status_code == 204
    cookie = SimpleCookie()
    cookie.load(response.headers["set-cookie"])
    assert cookie["session"].value == ""
    assert int(cookie["session"]["max-age"]) == 0
    assert cookie["session"]["path"] == "/"


async def test_b8_unknown_email_and_wrong_password_give_the_same_401_body(
    client: httpx.AsyncClient,
) -> None:
    unknown = await client.post(
        LOGIN,
        json=_credentials(email="nobody@example.com"),
        headers={"Origin": ORIGIN, **SAME_REQUEST_ID},
    )
    wrong = await client.post(
        LOGIN,
        json=_credentials(password=WRONG_PASSWORD),
        headers={"Origin": ORIGIN, **SAME_REQUEST_ID},
    )

    assert unknown.status_code == wrong.status_code == 401
    assert unknown.content == wrong.content
    assert "set-cookie" not in unknown.headers
    assert OPERATOR_EMAIL not in wrong.text


async def test_b8_the_sixth_login_in_a_minute_answers_429(client: httpx.AsyncClient) -> None:
    statuses = [
        (await _login(client, password=WRONG_PASSWORD)).status_code for _ in range(MAX_LOGINS)
    ]
    sixth = await _login(client, password=WRONG_PASSWORD)
    # Even the right password is refused once the limit is hit.
    seventh = await _login(client)

    assert statuses == [401] * MAX_LOGINS
    assert sixth.status_code == 429
    assert sixth.headers["content-type"] == "application/problem+json"
    assert seventh.status_code == 429


async def test_login_rejects_extra_fields_and_missing_fields_with_422(
    client: httpx.AsyncClient,
) -> None:
    extra = await client.post(
        LOGIN, json={**_credentials(), "role": "admin"}, headers={"Origin": ORIGIN}
    )
    missing = await client.post(LOGIN, json={"email": OPERATOR_EMAIL}, headers={"Origin": ORIGIN})

    assert extra.status_code == missing.status_code == 422


async def test_login_body_over_the_limit_answers_413(client: httpx.AsyncClient) -> None:
    response = await client.post(
        LOGIN,
        content=b'{"email": "' + b"a" * 2000 + b'"}',
        headers={"Origin": ORIGIN, "Content-Type": "application/json"},
    )

    assert response.status_code == 413


# --- alerts limit -----------------------------------------------------------------------------


@pytest.mark.parametrize("limit", ["0", "201", "-1", "abc", "1000"])
async def test_a_limit_out_of_range_answers_422_before_the_query(
    client: httpx.AsyncClient, setup: Setup, limit: str
) -> None:
    response = await client.get(
        f"/v1/alerts?limit={limit}", headers=_cookie_header(_session_cookie())
    )

    assert response.status_code == 422
    assert setup.reader.requested_limits == []


async def test_alerts_default_to_100_and_pass_the_given_limit(
    client: httpx.AsyncClient, setup: Setup
) -> None:
    await client.get("/v1/alerts", headers=_cookie_header(_session_cookie()))
    await client.get("/v1/alerts?limit=200", headers=_cookie_header(_session_cookie()))
    await client.get("/v1/alerts?limit=1", headers=_cookie_header(_session_cookie()))

    assert setup.reader.requested_limits == [100, 200, 1]


async def test_alerts_have_the_documented_shape(client: httpx.AsyncClient) -> None:
    response = await client.get("/v1/alerts", headers=_cookie_header(_session_cookie()))

    body = response.json()
    assert [a["plate"] for a in body] == ["ABC002", "ABC001"]
    assert set(body[0]) == {
        "id",
        "alert_type",
        "severity",
        "vehicle_id",
        "plate",
        "zone",
        "triggered_at",
        "message",
    }
    assert set(body[0]["zone"]) == {"id", "name", "zone_type"}


# --- B5, B6 -----------------------------------------------------------------------------------


async def test_b5_an_unexpected_error_answers_a_generic_500_without_internals() -> None:
    setup = Setup(reader=ExplodingRead())
    async with setup.client() as http:
        response = await http.get("/v1/vehicles", headers=_cookie_header(_session_cookie()))

    assert response.status_code == 500
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["title"] == "Internal server error"
    assert body["request_id"]
    assert "secret" not in response.text
    assert "/srv/app" not in response.text
    assert "Traceback" not in response.text


async def test_b6_security_headers_are_on_every_kind_of_response() -> None:
    setup = Setup()
    exploding = Setup(reader=ExplodingRead())
    async with setup.client() as http, exploding.client() as broken:
        responses = [
            await http.get("/v1/vehicles", headers=_cookie_header(_session_cookie())),  # 200
            await http.get("/v1/vehicles"),  # 401
            await http.get("/v1/alerts?limit=0", headers=_cookie_header(_session_cookie())),  # 422
            await http.get("/nope", headers=_cookie_header(_session_cookie())),  # 404
            await broken.get("/v1/vehicles", headers=_cookie_header(_session_cookie())),  # 500
            await http.post(LOGIN, json=_credentials()),  # 403
            await http.get("/health"),
        ]

    assert [r.status_code for r in responses] == [200, 401, 422, 404, 500, 403, 200]
    for response in responses:
        for name, value in SECURITY_HEADERS.items():
            assert response.headers[name] == value
        assert response.headers["x-request-id"]


async def test_problem_bodies_never_leak_validation_details(client: httpx.AsyncClient) -> None:
    response = await client.get("/v1/alerts?limit=abc", headers=_cookie_header(_session_cookie()))

    assert "abc" not in response.text
    assert set(response.json()) == {"type", "title", "status", "request_id"}


# --- SSE --------------------------------------------------------------------------------------


async def test_the_stream_answers_401_without_a_session(client: httpx.AsyncClient) -> None:
    response = await client.get("/v1/stream")

    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"


def _stream_headers() -> dict[str, str]:
    return _cookie_header(_session_cookie())


async def test_the_first_event_is_the_snapshot_with_vehicles_and_open_alerts(
    setup: Setup,
) -> None:
    stream = await open_stream(setup.app, "/v1/stream", _stream_headers())
    try:
        first = (await stream.next_events(1))[0]
    finally:
        await stream.close()

    assert first.event == "snapshot"
    assert [v["plate"] for v in first.data["vehicles"]] == ["ABC001", "ABC002"]
    assert [a["plate"] for a in first.data["open_alerts"]] == ["ABC002", "ABC001"]
    assert stream.status == 200
    assert stream.headers["content-type"].startswith("text/event-stream")
    assert stream.headers["cache-control"] == "no-store"
    assert stream.headers["x-accel-buffering"] == "no"


async def test_changes_and_alerts_follow_the_snapshot(setup: Setup) -> None:
    stream = await open_stream(setup.app, "/v1/stream", _stream_headers())
    try:
        await stream.next_events(1)
        for number in (3, 4, 3):
            setup.feed.vehicle_changed(uuid.uuid4(), vehicle_view(number))
        new_alert = alert_view(5)
        setup.feed.alert_raised(new_alert.id, new_alert)
        events = await stream.next_events(2)
    finally:
        await stream.close()

    by_name = {e.event: e for e in events}
    assert sorted(v["plate"] for v in by_name["vehicles.updated"].data["vehicles"]) == [
        "ABC003",
        "ABC004",
    ]
    created = by_name["alert.created"]
    assert created.id == str(new_alert.id)
    assert created.data["id"] == str(new_alert.id)
    assert created.data["plate"] == "ABC005"


async def test_an_idle_stream_sends_heartbeats(setup: Setup) -> None:
    stream = await open_stream(setup.app, "/v1/stream", _stream_headers())
    try:
        events = await stream.next_events(3)  # snapshot + two heartbeats (0.2 s apart)
    finally:
        await stream.close()

    assert [e.event for e in events] == ["snapshot", "heartbeat", "heartbeat"]
    assert datetime.fromisoformat(events[1].data["ts"]).tzinfo is not None


async def test_a_closed_connection_is_removed_from_the_feed(setup: Setup) -> None:
    stream = await open_stream(setup.app, "/v1/stream", _stream_headers())
    await stream.next_events(1)
    assert setup.feed.subscriber_count() == 1

    await stream.close()

    assert setup.feed.subscriber_count() == 0


async def test_a_failing_snapshot_leaves_no_subscription_behind() -> None:
    setup = Setup(reader=ExplodingRead())
    async with setup.client() as http:
        response = await http.get("/v1/stream", headers=_cookie_header(_session_cookie()))

    assert response.status_code == 500
    assert setup.feed.subscriber_count() == 0


async def test_a_failing_snapshot_build_leaves_no_subscription_behind() -> None:
    broken = vehicle_view(1, status="flying")  # the snapshot cannot be serialized
    setup = Setup(reader=FakeFleetRead(vehicles=[broken]))
    async with setup.client() as http:
        response = await http.get("/v1/stream", headers=_cookie_header(_session_cookie()))

    assert response.status_code == 500
    assert setup.feed.subscriber_count() == 0


async def test_a_cancelled_connection_is_removed_from_the_feed(setup: Setup) -> None:
    stream = await open_stream(setup.app, "/v1/stream", _stream_headers())
    await stream.next_events(1)
    assert setup.feed.subscriber_count() == 1

    stream.task.cancel()  # the server drops the task, as on shutdown
    await asyncio.wait({stream.task}, timeout=2.0)

    assert setup.feed.subscriber_count() == 0


async def test_b1_an_open_stream_ends_when_its_session_expires() -> None:
    clock = FixedClock(datetime.now(UTC))
    setup = Setup(clock=clock)
    stream = await open_stream(setup.app, "/v1/stream", _stream_headers())
    try:
        await stream.next_events(1)
        clock.advance(SESSION_TTL.total_seconds() + 1)

        assert await stream.wait_closed(2.0)
    finally:
        await stream.close()
    assert setup.feed.subscriber_count() == 0


async def test_the_stream_ends_when_the_feed_consumer_dies(setup: Setup) -> None:
    stream = await open_stream(setup.app, "/v1/stream", _stream_headers())
    try:
        await stream.next_events(1)
        setup.feed_alive = False

        assert await stream.wait_closed(2.0)
    finally:
        await stream.close()


async def test_a_new_stream_answers_503_problem_json_when_the_feed_consumer_is_dead() -> None:
    setup = Setup(feed_alive=False)
    async with setup.client() as http:
        response = await http.get("/v1/stream", headers=_cookie_header(_session_cookie()))

    assert response.status_code == 503
    assert response.headers["content-type"].startswith("application/problem+json")
    assert setup.feed.subscriber_count() == 0


async def test_the_stream_does_not_block_the_event_loop_while_idle(setup: Setup) -> None:
    stream = await open_stream(setup.app, "/v1/stream", _stream_headers())
    try:
        await stream.next_events(1)
        started = time.monotonic()
        await asyncio.sleep(0.05)
        assert time.monotonic() - started < 0.5
    finally:
        await stream.close()


class ChangingDuringSnapshot(FakeFleetRead):
    """A vehicle changes while the snapshot is being read."""

    def __init__(self, feed_ref: list[LiveFleetFeed]) -> None:
        super().__init__(vehicles=[vehicle_view(1)])
        self._feed_ref = feed_ref

    async def list_vehicles(self, plate: str | None = None) -> Sequence[VehicleView]:
        self._feed_ref[0].vehicle_changed(uuid.uuid4(), vehicle_view(9))
        return await super().list_vehicles(plate)


async def test_a_change_during_the_snapshot_read_is_delivered_after_it() -> None:
    holder: list[LiveFleetFeed] = []
    setup = Setup(reader=ChangingDuringSnapshot(holder))
    holder.append(setup.feed)
    stream = await open_stream(setup.app, "/v1/stream", _stream_headers())
    try:
        events = await stream.next_events(2)
    finally:
        await stream.close()

    assert [e.event for e in events] == ["snapshot", "vehicles.updated"]
    assert events[1].data["vehicles"][0]["plate"] == "ABC009"


async def _attempts_from(setup: Setup, forwarded: list[str]) -> list[int]:
    async with setup.client() as http:
        return [
            (
                await http.post(
                    LOGIN,
                    json=_credentials(password=WRONG_PASSWORD),
                    headers={"Origin": ORIGIN, "X-Forwarded-For": address},
                )
            ).status_code
            for address in forwarded
        ]


async def test_forwarded_for_is_ignored_unless_it_is_trusted() -> None:
    # Six different forged addresses still share the budget of the one socket peer.
    forged = [f"203.0.113.{n}" for n in range(MAX_LOGINS + 1)]

    statuses = await _attempts_from(Setup(trust_forwarded_for=False), forged)

    assert statuses == [401] * MAX_LOGINS + [429]


async def test_behind_the_proxy_each_client_address_has_its_own_budget() -> None:
    # The last hop is the one the proxy appended; what the client sent before it is ignored.
    spoofed = [f"198.51.100.{n}, 203.0.113.7" for n in range(MAX_LOGINS + 1)]
    other_client = ["203.0.113.8"]

    statuses = await _attempts_from(Setup(trust_forwarded_for=True), spoofed + other_client)

    assert statuses == [401] * MAX_LOGINS + [429, 401]


async def test_health_is_unavailable_when_the_feed_consumer_is_dead() -> None:
    setup = Setup(feed_alive=False)
    async with setup.client() as http:
        response = await http.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
